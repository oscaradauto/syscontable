"""Pruebas de integración del CRUD de comprobantes contra MySQL.

Solo se ejecutan cuando APP_ENV=test y DATABASE_NAME=syscontable_test.
No utilizar esta suite contra la base habitual de desarrollo o producción.
"""
import os
import unittest
from datetime import date
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.app.core.config import settings
from backend.app.core.database import SessionLocal, engine
from backend.app.main import app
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
        empresa = Empresa(
            ruc=f"{int(uuid4().int % 10**11):011d}",
            razon_social="EMPRESA PRUEBA INTEGRACION SYSContable",
            activo=True,
        )
        cls.db.add(empresa)
        cls.db.commit()
        cls.db.refresh(empresa)
        cls.empresa_id = empresa.id
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "client"):
            cls.client.close()
        if hasattr(cls, "db"):
            empresa = cls.db.get(Empresa, cls.empresa_id)
            if empresa is not None:
                cls.db.delete(empresa)
                cls.db.commit()
            cls.db.close()

    def _payload(self, serie="F001", numero="900001"):
        return {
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

    def test_ciclo_crud_y_control_de_duplicados(self):
        url = f"/api/v1/empresas/{self.empresa_id}/comprobantes"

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

    def test_registra_nota_credito_con_importes_negativos(self):
        url = f"/api/v1/empresas/{self.empresa_id}/comprobantes"
        payload = self._payload(serie="FC01", numero="900002")
        payload.update({
            "tipo_comprobante": "07",
            "tipo_comprobante_modificado": "01",
            "serie_modificada": "F001",
            "numero_modificado": "900001",
            "fecha_emision_modificada": date.today().isoformat(),
            "base_gravada": "-100.00",
            "igv": "-18.00",
            "importe_total": "-118.00",
        })

        respuesta = self.client.post(url, json=payload)
        self.assertEqual(respuesta.status_code, 201, respuesta.text)
        self.assertEqual(respuesta.json()["importe_total"], "-118.00")
        self.assertEqual(respuesta.json()["tipo_comprobante_modificado"], "01")


if __name__ == "__main__":
    unittest.main()
