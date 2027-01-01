"""Pruebas de API local con base SQLite aislada y SUNAT bloqueada."""
import json
import unittest
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from sqlalchemy import create_engine, DefaultClause, MetaData, select, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.app.core.database import get_db
from backend.app.core.identidad_comprobante import clave_comprobante, huella_clave
from backend.app.main import app
from backend.app.models.empresa import Empresa
from backend.app.models.libro_diario import AsientoContable, LineaAsiento
from backend.app.models.comprobante import Comprobante
from backend.app.models.cuenta_contable import CuentaContable, ClasificacionContable
from tests.local_api_client import LocalTestClient
from tests.test_sire_descarga import txt, zip_bytes, RUC, PERIODO


class ImportacionSireTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite+pysqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
        self.addCleanup(self.engine.dispose)
        metadata = MetaData()
        for model in (Empresa, Comprobante, CuentaContable, ClasificacionContable, AsientoContable, LineaAsiento):
            t = model.__table__.to_metadata(metadata)
            if "fecha_actualizacion" in t.c:
                t.c.fecha_actualizacion.server_default = DefaultClause(text("CURRENT_TIMESTAMP"))
        metadata.create_all(self.engine)
        with Session(self.engine) as db:
            db.add_all([Empresa(id=1, ruc=RUC, razon_social="A", activo=True),
                        Empresa(id=2, ruc="20111111111", razon_social="B", activo=True)])
            db.commit()

        def session():
            with Session(self.engine) as db:
                yield db
        app.dependency_overrides[get_db] = session
        self.addCleanup(app.dependency_overrides.pop, get_db, None)
        self.client = LocalTestClient(app)
        self.addCleanup(self.client.close)
        p = patch("requests.Session.request", side_effect=AssertionError("No debe llamar SUNAT"))
        p.start()
        self.addCleanup(p.stop)

    def call(self, content, libro="rvie", *, empresa=1, origen="PROPUESTA NO PRESENTADA", huella=None, seleccion=None, soles="true"):
        action = "previsualizar" if huella is None else "confirmar"
        data = {"origen": origen, "ticket": "202603080000084", "soles": soles}
        if huella is not None:
            data.update(huella=huella, seleccion=json.dumps(seleccion))
        return self.client.post(f"/api/v1/empresas/{empresa}/sire-importacion/{libro}/{PERIODO}/{action}",
                                files={"archivo": ("original.zip", content)}, data=data)

    def preview(self, content, libro="rvie", **kw):
        r = self.call(content, libro, **kw)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def rows(self):
        with Session(self.engine) as db:
            return list(db.scalars(select(Comprobante).order_by(Comprobante.id)))

    def test_ventas_propuesta_y_presentado_no_duplican(self):
        data = txt()
        p = self.preview(data)
        self.assertEqual(p["nuevos"], 1)
        self.assertEqual(self.rows(), [])
        r = self.call(data, huella=p["huella"], seleccion=[1])
        self.assertEqual(r.status_code, 200, r.text)
        row = self.rows()[0]
        self.assertEqual(r.json()["comprobante_ids"], [row.id])
        self.assertEqual(row.origen, "SIRE")
        self.assertEqual(row.periodo_tributario, PERIODO)
        self.assertEqual(row.importe_total, Decimal("118"))
        self.assertEqual(row.fuente_sire["car"], "CAR")
        self.assertIsNone(row.datos_sire)
        p2 = self.preview(data, origen="REGISTRO PRESENTADO")
        self.assertEqual(p2["filas"][0]["estado"], "YA_REGISTRADO")
        self.assertEqual(p2["filas"][0]["comprobante_id"], row.id)
        self.assertEqual(self.call(data, huella=p["huella"], seleccion=[1]).status_code, 409)
        self.assertEqual(len(self.rows()), 1)

    def test_compras_mismo_numero_proveedores_distintos_y_cuenta_compartida(self):
        data = zip_bytes(("a.txt", txt("rce")), ("b.txt", txt("rce", contraparte="20111111111")))
        with Session(self.engine) as db:
            db.add(CuentaContable(empresa_id=1, codigo="60", nombre="Compras", imputable=True, activa=True))
            db.commit()
            db.add(ClasificacionContable(empresa_id=1, libro="rce", periodo=PERIODO, tipo="01", serie="F001",
                                         numero="1", tipo_documento="6", contraparte="20987654321", cuenta_codigo="60"))
            db.commit()
        p = self.preview(data, "rce", origen="REGISTRO PRESENTADO")
        self.assertEqual(p["nuevos"], 2)
        r = self.call(data, "rce", origen="REGISTRO PRESENTADO", huella=p["huella"], seleccion=[1,2])
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(len(self.rows()), 2)
        local = self.client.get(f"/api/v1/empresas/1/comprobantes-contables/rce/{PERIODO}").json()
        self.assertEqual(len(local["documentos"]), 2)
        clas = self.client.get(f"/api/v1/empresas/1/clasificacion-contable/rce/{PERIODO}").json()
        self.assertEqual(clas["clasificaciones"][0]["cuenta"], "60")

    def test_bloquea_archivo_ajeno_y_moneda_no_confirmada(self):
        for data, kw in ((txt(ruc="20111111111"), {}), (txt(periodo="202610"), {}),
                         (txt(), {"empresa": 2}), (txt(), {"soles":"false"})):
            self.assertEqual(self.call(data, **kw).status_code, 400)
        self.assertEqual(self.rows(), [])

    def test_revisa_duplicados_y_montos_invalidos_y_moneda(self):
        data = txt() + txt(numero="1") + txt(numero="2", total="119") + txt(numero="3", moneda="USD") + txt(numero="4")
        p = self.preview(data)
        self.assertEqual(p["nuevos"], 1)
        self.assertEqual([f["estado"] for f in p["filas"]], ["REVISAR"]*4 + ["NUEVO"])
        self.assertEqual(self.call(data, huella=p["huella"], seleccion=[1,5]).status_code, 409)
        self.assertEqual(self.rows(), [])
        self.assertEqual(self.call(data, huella=p["huella"], seleccion=[5]).status_code, 200)
        self.assertEqual(len(self.rows()), 1)

    def test_archivo_modificado_o_registro_local_no_sobrescrito(self):
        data = txt()
        p = self.preview(data)
        self.assertEqual(self.call(txt(numero="5"), huella=p["huella"], seleccion=[1]).status_code, 409)
        with Session(self.engine) as db:
            db.add(Comprobante(empresa_id=1, tipo_operacion="VENTA", tipo_comprobante="01", serie="f001", numero="1",
                               numero_documento_contraparte="20987654321", razon_social_contraparte="C",
                               fecha_emision=date(2026,11,10), importe_total=Decimal("150")))
            db.commit()
        self.assertEqual(self.call(data, huella=p["huella"], seleccion=[1]).status_code, 409)
        self.assertEqual(self.rows()[0].importe_total, Decimal("150"))
        self.assertIsNone(self.rows()[0].periodo_tributario)

    def test_identidad_ventas_y_compras(self):
        def h(op, numero, doc):
            return huella_clave(clave_comprobante(op,"01","f001",numero,doc))
        self.assertEqual(h("VENTA","0001","a"),h("VENTA","1","b"))
        self.assertNotEqual(h("COMPRA","1","a"),h("COMPRA","1","b"))
        self.assertEqual(h("COMPRA","0001","a"),h("COMPRA","1","A"))
