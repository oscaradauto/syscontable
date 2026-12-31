"""Pruebas de integración del CRUD de comprobantes contra MySQL.

Solo se ejecutan cuando APP_ENV=test y DATABASE_NAME=syscontable_test.
No utilizar esta suite contra la base habitual de desarrollo o producción.
"""
import io
import json
import os
import unittest
from datetime import date, timedelta
from uuid import uuid4

from tests.local_api_client import LocalTestClient
from openpyxl import Workbook

from backend.app.core.config import settings
from backend.app.core.database import SessionLocal, engine
from backend.app.main import app
from backend.app.models.comprobante import Comprobante
from backend.app.models.empresa import Empresa


RUN_INTEGRATION = (
    os.getenv("APP_ENV") == "test"
    and os.getenv("DATABASE_NAME") == "syscontable_test"
    and settings.APP_ENV == "test"
    and engine.url.database == "syscontable_test"
)


@unittest.skipUnless(
    RUN_INTEGRATION,
    "Suite MySQL desactivada. Usa scripts/run-integration-tests.ps1.",
)
class ComprobantesMySQLIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if engine.url.database != "syscontable_test":
            raise RuntimeError(
                "Protección: las pruebas solo pueden usar syscontable_test."
            )

        cls.db = SessionLocal()
        cls.empresa_id = cls._crear_empresa("EMPRESA PRUEBA INTEGRACION SYSContable")
        cls.otra_empresa_id = cls._crear_empresa("SEGUNDA EMPRESA PRUEBA INTEGRACION")
        cls.client = LocalTestClient(app)

    @classmethod
    def _crear_empresa(cls, razon_social):
        empresa = Empresa(
            ruc=f"{int(uuid4().int % 10**11):011d}",
            razon_social=razon_social,
            activo=True,
        )
        cls.db.add(empresa)
        cls.db.commit()
        cls.db.refresh(empresa)
        return empresa.id

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "client"):
            cls.client.close()
        if hasattr(cls, "db"):
            for empresa_id in (
                getattr(cls, "empresa_id", None),
                getattr(cls, "otra_empresa_id", None),
            ):
                if empresa_id is not None:
                    empresa = cls.db.get(Empresa, empresa_id)
                    if empresa is not None:
                        cls.db.delete(empresa)
            cls.db.commit()
            cls.db.close()

    def _url(self, empresa_id=None):
        empresa_id = empresa_id or self.empresa_id
        return f"/api/v1/empresas/{empresa_id}/comprobantes"

    def _payload(self, serie="F001", numero="900001", **changes):
        payload = {
            "tipo_operacion": "VENTA",
            "tipo_comprobante": "01",
            "serie": serie,
            "numero": numero,
            "tipo_documento_contraparte": "6",
            "numero_documento_contraparte": "20123456789",
            "razon_social_contraparte": "CLIENTE DE PRUEBA",
            "fecha_emision": date.today().isoformat(),
            "codigo_moneda": "PEN",
            "base_gravada": "100.00",
            "igv": "18.00",
            "importe_total": "118.00",
            "origen": "MANUAL",
        }
        payload.update(changes)
        return payload

    def _crear(self, payload=None, empresa_id=None):
        response = self.client.post(
            self._url(empresa_id),
            json=payload or self._payload(),
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def _cambiar_estado(self, comprobante_id, estado):
        # Usar una sesión nueva evita conservar el snapshot REPEATABLE READ
        # abierto por otros tests y permite ver los commits del TestClient.
        with SessionLocal() as db:
            comprobante = db.get(Comprobante, comprobante_id)
            self.assertIsNotNone(
                comprobante,
                f"No se encontró el comprobante {comprobante_id} para cambiarlo a {estado}.",
            )
            comprobante.estado = estado
            db.commit()

    def test_ciclo_crud_y_control_de_duplicados(self):
        url = self._url()
        creado = self.client.post(url, json=self._payload())
        self.assertEqual(creado.status_code, 201, creado.text)
        comprobante = creado.json()
        comprobante_id = comprobante["id"]
        self.assertEqual(comprobante["estado"], "REGISTRADO")
        self.assertEqual(comprobante["importe_total"], "118.00")

        duplicado = self.client.post(url, json=self._payload())
        self.assertEqual(duplicado.status_code, 409, duplicado.text)

        listado = self.client.get(url, params={"tipo_operacion": "VENTA"})
        self.assertEqual(listado.status_code, 200, listado.text)
        self.assertTrue(any(item["id"] == comprobante_id for item in listado.json()))

        detalle_url = f"{url}/{comprobante_id}"
        detalle = self.client.get(detalle_url)
        self.assertEqual(detalle.status_code, 200, detalle.text)

        actualizado = self.client.patch(
            detalle_url,
            json={"razon_social_contraparte": "CLIENTE ACTUALIZADO"},
        )
        self.assertEqual(actualizado.status_code, 200, actualizado.text)
        self.assertEqual(
            actualizado.json()["razon_social_contraparte"],
            "CLIENTE ACTUALIZADO",
        )

        eliminado = self.client.delete(detalle_url)
        self.assertEqual(eliminado.status_code, 204, eliminado.text)

        inexistente = self.client.get(detalle_url)
        self.assertEqual(inexistente.status_code, 404, inexistente.text)

    def test_persiste_e_invalida_perfil_sire(self):
        creado = self._crear(self._payload(serie="FSIR", numero="910001"))
        url = f"{self._url()}/{creado['id']}"
        perfil = {"forma_emision": "ELECTRONICO", "confirmado": True}
        respuesta = self.client.patch(url, json={"datos_sire": perfil})
        self.assertEqual(respuesta.status_code, 200, respuesta.text)
        detalle = self.client.get(url)
        self.assertEqual(detalle.status_code, 200, detalle.text)
        self.assertEqual(detalle.json()["datos_sire"]["forma_emision"], "ELECTRONICO")
        self.assertTrue(detalle.json()["datos_sire"]["confirmado"])
        respuesta = self.client.patch(url, json={"razon_social_contraparte": "CLIENTE CORREGIDO"})
        self.assertEqual(respuesta.status_code, 200, respuesta.text)
        self.assertIsNone(self.client.get(url).json()["datos_sire"])
        self.assertEqual(self.client.delete(url).status_code, 204)

    def test_registra_comprobante_de_compra(self):
        payload = self._payload(
            serie="E001",
            numero="800001",
            tipo_operacion="COMPRA",
            razon_social_contraparte="PROVEEDOR DE PRUEBA",
            numero_documento_contraparte="20111111111",
        )
        creado = self._crear(payload)

        self.assertEqual(creado["tipo_operacion"], "COMPRA")
        self.assertEqual(creado["razon_social_contraparte"], "PROVEEDOR DE PRUEBA")

        listado = self.client.get(self._url(), params={"tipo_operacion": "COMPRA"})
        self.assertEqual(listado.status_code, 200, listado.text)
        self.assertIn(creado["id"], [item["id"] for item in listado.json()])

    def test_registra_nota_credito_con_importes_negativos(self):
        payload = self._payload(
            serie="FC01",
            numero="900002",
            tipo_comprobante="07",
            tipo_comprobante_modificado="01",
            serie_modificada="F001",
            numero_modificado="900001",
            fecha_emision_modificada=date.today().isoformat(),
            base_gravada="-100.00",
            igv="-18.00",
            importe_total="-118.00",
        )
        respuesta = self.client.post(self._url(), json=payload)
        self.assertEqual(respuesta.status_code, 201, respuesta.text)
        self.assertEqual(respuesta.json()["importe_total"], "-118.00")
        self.assertEqual(respuesta.json()["tipo_comprobante_modificado"], "01")

    def test_registra_nota_de_debito_con_referencia(self):
        payload = self._payload(
            serie="FD01",
            numero="900003",
            tipo_comprobante="08",
            tipo_comprobante_modificado="01",
            serie_modificada="F001",
            numero_modificado="900010",
            fecha_emision_modificada=date.today().isoformat(),
            base_gravada="50.00",
            igv="9.00",
            importe_total="59.00",
        )
        creado = self._crear(payload)

        self.assertEqual(creado["tipo_comprobante"], "08")
        self.assertEqual(creado["importe_total"], "59.00")
        self.assertEqual(creado["serie_modificada"], "F001")
        self.assertEqual(creado["numero_modificado"], "900010")

    def test_rechaza_referencia_incompleta_de_nota(self):
        payload = self._payload(
            serie="FC02",
            numero="900004",
            tipo_comprobante="07",
            tipo_comprobante_modificado="01",
            serie_modificada="F001",
            # Falta numero_modificado y fecha_emision_modificada.
        )
        respuesta = self.client.post(self._url(), json=payload)

        self.assertEqual(respuesta.status_code, 422, respuesta.text)

    def test_bloquea_edicion_y_eliminacion_de_validados_y_conciliados(self):
        validadado = self._crear(
            self._payload(serie="FVAL", numero="900005")
        )
        conciliado = self._crear(
            self._payload(serie="FCON", numero="900006")
        )
        self._cambiar_estado(validadado["id"], "VALIDADO")
        self._cambiar_estado(conciliado["id"], "CONCILIADO")

        for comprobante in (validadado, conciliado):
            detalle_url = f"{self._url()}/{comprobante['id']}"
            edicion = self.client.patch(
                detalle_url,
                json={"razon_social_contraparte": "CAMBIO NO PERMITIDO"},
            )
            self.assertEqual(edicion.status_code, 409, edicion.text)

            eliminacion = self.client.delete(detalle_url)
            self.assertEqual(eliminacion.status_code, 409, eliminacion.text)

    def test_aislamiento_entre_empresas(self):
        comprobante = self._crear(
            self._payload(serie="FISO", numero="900007")
        )
        otra_empresa_url = self._url(self.otra_empresa_id)

        listado_ajeno = self.client.get(otra_empresa_url)
        self.assertEqual(listado_ajeno.status_code, 200, listado_ajeno.text)
        self.assertEqual(listado_ajeno.json(), [])

        detalle_ajeno = self.client.get(
            f"{otra_empresa_url}/{comprobante['id']}"
        )
        self.assertEqual(detalle_ajeno.status_code, 404, detalle_ajeno.text)

        edicion_ajena = self.client.patch(
            f"{otra_empresa_url}/{comprobante['id']}",
            json={"razon_social_contraparte": "NO DEBE MODIFICARSE"},
        )
        self.assertEqual(edicion_ajena.status_code, 404, edicion_ajena.text)

        eliminacion_ajena = self.client.delete(
            f"{otra_empresa_url}/{comprobante['id']}"
        )
        self.assertEqual(eliminacion_ajena.status_code, 404, eliminacion_ajena.text)

        detalle_propio = self.client.get(
            f"{self._url()}/{comprobante['id']}"
        )
        self.assertEqual(detalle_propio.status_code, 200, detalle_propio.text)
        self.assertEqual(
            detalle_propio.json()["razon_social_contraparte"],
            "CLIENTE DE PRUEBA",
        )

    def test_filtros_por_operacion_estado_fechas_y_paginacion(self):
        hoy = date.today()
        venta_antigua = self._crear(
            self._payload(
                serie="FF01",
                numero="900008",
                fecha_emision=(hoy - timedelta(days=10)).isoformat(),
            )
        )
        venta_hoy = self._crear(
            self._payload(
                serie="FF02",
                numero="900009",
                fecha_emision=hoy.isoformat(),
            )
        )
        compra_hoy = self._crear(
            self._payload(
                serie="EF01",
                numero="800002",
                tipo_operacion="COMPRA",
                fecha_emision=hoy.isoformat(),
            )
        )
        self._cambiar_estado(venta_hoy["id"], "OBSERVADO")

        por_operacion = self.client.get(
            self._url(), params={"tipo_operacion": "COMPRA"}
        )
        self.assertEqual(por_operacion.status_code, 200, por_operacion.text)
        ids_compra = {item["id"] for item in por_operacion.json()}
        self.assertIn(compra_hoy["id"], ids_compra)
        self.assertNotIn(venta_hoy["id"], ids_compra)

        por_estado = self.client.get(
            self._url(), params={"estado": "OBSERVADO"}
        )
        self.assertEqual(por_estado.status_code, 200, por_estado.text)
        self.assertEqual(
            [item["id"] for item in por_estado.json()],
            [venta_hoy["id"]],
        )

        por_fecha = self.client.get(
            self._url(),
            params={
                "fecha_desde": hoy.isoformat(),
                "fecha_hasta": hoy.isoformat(),
            },
        )
        self.assertEqual(por_fecha.status_code, 200, por_fecha.text)
        ids_fecha = {item["id"] for item in por_fecha.json()}
        self.assertIn(venta_hoy["id"], ids_fecha)
        self.assertIn(compra_hoy["id"], ids_fecha)
        self.assertNotIn(venta_antigua["id"], ids_fecha)

        paginado = self.client.get(
            self._url(), params={"tipo_operacion": "VENTA", "limit": 1}
        )
        self.assertEqual(paginado.status_code, 200, paginado.text)
        self.assertEqual(len(paginado.json()), 1)

        rango_invertido = self.client.get(
            self._url(),
            params={
                "fecha_desde": hoy.isoformat(),
                "fecha_hasta": (hoy - timedelta(days=1)).isoformat(),
            },
        )
        self.assertEqual(rango_invertido.status_code, 400, rango_invertido.text)


    def test_previsualiza_y_confirma_importacion_csv_sin_duplicar(self):
        self._crear(
            self._payload(serie="FCVS", numero="900099")
        )
        contenido = (
            "tipo_operacion,tipo_comprobante,serie,numero,"
            "tipo_documento_contraparte,numero_documento_contraparte,"
            "razon_social_contraparte,fecha_emision,importe_total\n"
            "VENTA,01,FCVS,900100,6,20123456789,CLIENTE NUEVO,29/12/2026,118.00\n"
            "VENTA,01,FCVS,900099,6,20123456789,CLIENTE EXISTENTE,29/12/2026,118.00\n"
            "VENTA,01,FCVS,900100,6,20123456789,CLIENTE REPETIDO,29/12/2026,118.00\n"
        ).encode("utf-8")
        archivos = {"archivo": ("lote.csv", contenido, "text/csv")}
        base = f"{self._url()}/importacion"

        vista = self.client.post(
            f"{base}/previsualizar",
            files=archivos,
        )
        self.assertEqual(vista.status_code, 200, vista.text)
        self.assertEqual(vista.json()["validos"], 1)
        self.assertEqual(vista.json()["duplicados_bd"], 1)
        self.assertEqual(vista.json()["duplicados_archivo"], 1)

        listado_antes = self.client.get(
            self._url(),
            params={"tipo_operacion": "VENTA"},
        )
        self.assertEqual(listado_antes.status_code, 200, listado_antes.text)
        self.assertNotIn(
            "900100",
            [item["numero"] for item in listado_antes.json()],
        )

        confirmacion = self.client.post(
            f"{base}/confirmar",
            files=archivos,
        )
        self.assertEqual(confirmacion.status_code, 200, confirmacion.text)
        self.assertEqual(confirmacion.json()["importados"], 1)

        listado_despues = self.client.get(
            self._url(),
            params={"tipo_operacion": "VENTA"},
        )
        self.assertEqual(listado_despues.status_code, 200, listado_despues.text)
        self.assertEqual(
            [item["numero"] for item in listado_despues.json()].count("900100"),
            1,
        )


    def test_importacion_excel_confirma_solo_filas_autorizadas(self):
        libro = Workbook()
        hoja = libro.active
        hoja.append([
            "tipo_operacion", "tipo_comprobante", "serie", "numero",
            "tipo_documento_contraparte", "numero_documento_contraparte",
            "razon_social_contraparte", "fecha_emision", "base_gravada", "igv", "importe_total",
        ])
        hoja.append(["VENTA", "01", "FXLS", "10101", "6", "20123456789", "CLIENTE", date.today(), 100, 18, 118])
        hoja.append(["COMPRA", "01", "EXLS", "10102", "6", "20123456789", "PROVEEDOR", date.today(), 100, 18, 118])
        buffer = io.BytesIO()
        libro.save(buffer)
        archivos = {"archivo": ("lote.xlsx", buffer.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
        base = f"{self._url()}/importacion"
        respuesta = self.client.post(f"{base}/previsualizar", files=archivos)
        self.assertEqual(respuesta.status_code, 200, respuesta.text)
        self.assertEqual(respuesta.json()["validos"], 2)
        confirmacion = self.client.post(
            f"{base}/confirmar", files=archivos,
            data={"filas_autorizadas": json.dumps([3])},
        )
        self.assertEqual(confirmacion.status_code, 200, confirmacion.text)
        self.assertEqual(confirmacion.json()["filas_importadas"], [3])
        self.assertEqual(confirmacion.json()["importados"], 1)
        listado = self.client.get(self._url()).json()
        guardados = {item["numero"]: item for item in listado}
        self.assertNotIn("10101", guardados)
        self.assertEqual(guardados["10102"]["origen"], "EXCEL")
        self.assertEqual(guardados["10102"]["tipo_operacion"], "COMPRA")
        self.assertEqual(guardados["10102"]["importe_total"], "118.00")

        # Al intentar confirmar la misma fila, no se guarda la fila no autorizada.
        conflicto = self.client.post(
            f"{base}/confirmar", files=archivos,
            data={"filas_autorizadas": json.dumps([3])},
        )
        self.assertEqual(conflicto.status_code, 409, conflicto.text)
        self.assertNotIn("10101", [item["numero"] for item in self.client.get(self._url()).json()])


if __name__ == "__main__":
    unittest.main()
