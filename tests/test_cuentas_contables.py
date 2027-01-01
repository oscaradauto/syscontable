"""API real con SQLite aislado, sin llamadas a SUNAT."""
import unittest
from datetime import date
from decimal import Decimal
from unittest.mock import patch
from importlib import import_module

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, DefaultClause, MetaData, text, inspect
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.app.core.database import get_db
from backend.app.main import app
from backend.app.models.empresa import Empresa
from backend.app.models.comprobante import Comprobante
from backend.app.models.cuenta_contable import CuentaContable, ClasificacionContable
from tests.fixtures_plan_contable import cuentas_iniciales
from tests.local_api_client import LocalTestClient

PER = "202612"
DOC = dict(tipo="01", serie="F001", numero="000012", tipo_documento="6", contraparte="20987654321")


def cuenta(codigo, imputable=True, activa=True):
    return dict(codigo=codigo, nombre="Cuenta " + codigo, imputable=imputable, activa=activa)


class CuentasTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite+pysqlite:///:memory:", poolclass=StaticPool,
                                    connect_args={"check_same_thread": False})
        self.addCleanup(self.engine.dispose)
        metadata = MetaData()
        for model in (Empresa, Comprobante):
            table = model.__table__.to_metadata(metadata)
            table.c.fecha_actualizacion.server_default = DefaultClause(text("CURRENT_TIMESTAMP"))
        with self.engine.begin() as conn:
            conn.execute(text("PRAGMA foreign_keys=ON"))
            metadata.create_all(conn)
            migration = import_module("backend.migrations.versions.b7c3e19a5420_plan_contable")
            with Operations.context(MigrationContext.configure(conn)):
                migration.upgrade()
                import_module("backend.migrations.versions.d2e5a71c9b40_libro_diario_local").upgrade()
                import_module("backend.migrations.versions.e4a9c71b2d60_movimientos_cartera").upgrade()
            self.assertIn("cuentas_contables", inspect(conn).get_table_names())
            self.assertIn("clasificaciones_contables", inspect(conn).get_table_names())
        with Session(self.engine) as db:
            db.add_all([Empresa(id=7, ruc="20123456789", razon_social="A", activo=True),
                        Empresa(id=8, ruc="20111111111", razon_social="B", activo=True),
                        Empresa(id=9, ruc="20122222222", razon_social="C", activo=False)])
            db.commit()

        def session():
            with Session(self.engine) as db:
                yield db
        app.dependency_overrides[get_db] = session
        self.addCleanup(app.dependency_overrides.pop, get_db, None)
        self.client = LocalTestClient(app)
        self.addCleanup(self.client.close)
        self.net = patch("requests.Session.request", side_effect=AssertionError("No debe consultar SUNAT"))
        self.request = self.net.start()
        self.addCleanup(self.net.stop)

    def catalogo(self, empresa=7):
        return f"/api/v1/empresas/{empresa}/plan-contable"

    def clasif(self, empresa=7, libro="rce", periodo=PER):
        return f"/api/v1/empresas/{empresa}/clasificacion-contable/{libro}/{periodo}"

    def agregar(self, empresas=(7,), cuentas=None):
        for empresa in empresas:
            response = self.client.post(self.catalogo(empresa), json={
                "cuentas": cuentas if cuentas is not None else cuentas_iniciales()})
            self.assertEqual(response.status_code, 200, response.text)

    def set_cuenta(self, docs=None, codigo="6011", **opts):
        return self.client.put(self.clasif(**opts), json={"documentos": docs or [DOC], "cuenta": codigo})

    def test_empresas_vacias_y_vaciado_aislado(self):
        for empresa in (7, 8, 9):
            self.assertEqual(self.client.get(self.catalogo(empresa)).json(), [])
        self.agregar((7, 8))
        original = self.client.get(self.catalogo()).json()
        # Rechaza una confirmación desactualizada incluso si conserva la cantidad.
        obsoleto = [dict(c) for c in original]
        obsoleto[0]["nombre"] = "Otro nombre"
        r = self.client.post(self.catalogo()+"/vaciar", json={"cuentas": obsoleto})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.client.get(self.catalogo()).json(), original)
        with LocalTestClient(app, authorized=False) as client:
            self.assertEqual(client.post(self.catalogo()+"/vaciar", json={"cuentas": original}).status_code, 401)
        r = self.client.post(self.catalogo()+"/vaciar", json={"cuentas": original})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json(), [])
        self.assertEqual(self.client.get(self.catalogo(8)).json(), original)
        self.assertEqual(self.client.get(self.catalogo(9)).json(), [])
        # El plan vuelve a aceptar cuentas del usuario y no recupera las iniciales.
        self.agregar(cuentas=[cuenta("99")])
        self.assertEqual(self.client.get(self.catalogo()).json(), [cuenta("99")])

    def test_vaciar_no_elimina_clasificaciones(self):
        self.agregar()
        self.assertEqual(self.set_cuenta().status_code, 200)
        original = self.client.get(self.catalogo()).json()
        r = self.client.post(self.catalogo()+"/vaciar", json={"cuentas": original})
        self.assertEqual(r.status_code, 409)
        self.assertIn("cuentas asignadas", r.json()["detail"])
        self.assertEqual(self.client.get(self.catalogo()).json(), original)
        self.assertEqual(len(self.client.get(self.clasif()).json()["clasificaciones"]), 1)

    def test_depurar_conserva_uso_jerarquia_y_otra_empresa(self):
        self.agregar((7, 8))
        self.assertEqual(self.set_cuenta().status_code, 200)
        self.assertEqual(self.set_cuenta(codigo="70321", libro="rvie", periodo="202611").status_code, 200)
        original = self.client.get(self.catalogo()).json()
        url = self.catalogo()+"/depuracion"
        preview = self.client.get(url).json()
        esperadas = {"60", "601", "6011", "70", "703", "7032", "70321"}
        self.assertEqual({c["codigo"] for c in preview["protegidas"]}, esperadas)
        self.assertEqual(len(preview["libres"]), len(original)-len(esperadas))
        for c in preview["protegidas"]:
            if c["codigo"] == "60":
                self.assertIn("Agrupación de cuenta en uso", c["motivos"])
        # Nunca acepta una cuenta protegida aunque el cliente la incluya.
        r = self.client.post(url, json={"cuentas": original})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.client.get(self.catalogo()).json(), original)
        with LocalTestClient(app, authorized=False) as cliente:
            self.assertEqual(cliente.get(url).status_code, 401)
            self.assertEqual(cliente.post(url, json={"cuentas": preview["libres"]}).status_code, 401)
            self.assertEqual(cliente.get(self.catalogo()+"/comprobantes-asignados").status_code, 401)
        r = self.client.post(url, json={"cuentas": preview["libres"]})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["eliminadas"], len(original)-len(esperadas))
        self.assertEqual({c["codigo"] for c in r.json()["cuentas"]}, esperadas)
        self.assertEqual(self.client.get(self.catalogo(8)).json(), original)
        self.assertEqual(self.client.get(self.clasif()).json()["clasificaciones"][0]["cuenta"], "6011")
        self.assertEqual(self.client.get(url).json()["libres"], [])

    def test_depurar_revalida_si_se_asigna_una_cuenta_despues_del_preview(self):
        self.agregar()
        url = self.catalogo()+"/depuracion"
        preview = self.client.get(url).json()
        self.assertEqual(self.set_cuenta().status_code, 200)
        r = self.client.post(url, json={"cuentas": preview["libres"]})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.client.get(self.catalogo()).json(), preview["libres"])

    def test_comprobantes_asignados_paginados_filtrados_y_aislados(self):
        self.agregar((7, 8))
        self.assertEqual(self.set_cuenta().status_code, 200)
        self.assertEqual(self.set_cuenta(codigo="70321", libro="rvie", periodo="202611").status_code, 200)
        self.assertEqual(self.set_cuenta(empresa=8).status_code, 200)
        url = self.catalogo()+"/comprobantes-asignados"
        r = self.client.get(url, params={"por_pagina":1})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["total"], 2)
        fila = r.json()["filas"][0]
        self.assertEqual((fila["periodo"], fila["cuenta"], fila["contraparte"]), (PER,"6011",DOC["contraparte"]))
        self.assertEqual(self.client.get(url, params={"por_pagina":1,"pagina":2}).json()["filas"][0]["cuenta"],"70321")
        self.assertEqual(self.client.get(url, params={"codigo":"60"}).json()["total"],1)
        self.assertEqual(self.client.get(url, params={"origen":"DIARIO"}).json()["total"],0)
        self.assertEqual(self.client.get(url, params={"pagina":0}).status_code,422)
        self.assertEqual(self.client.get(self.catalogo(8)+"/comprobantes-asignados").json()["total"],1)

    def test_eliminar_cuenta_protege_jerarquia_clasificacion_y_empresa(self):
        cuentas = [cuenta("60", False), cuenta("601", False), cuenta("6011"), cuenta("6012")]
        self.agregar((7, 8), cuentas)
        self.assertEqual(self.set_cuenta().status_code, 200)
        for c in cuentas[:3]:
            r = self.client.post(self.catalogo()+"/"+c["codigo"]+"/eliminar", json=c)
            self.assertEqual(r.status_code, 409, r.text)
        r = self.client.post(self.catalogo()+"/6012/eliminar", json=dict(cuentas[3], nombre="Otro"))
        self.assertEqual(r.status_code, 409)
        r = self.client.post(self.catalogo()+"/6012/eliminar", json=cuentas[3])
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json(), cuentas[:3])
        self.assertEqual(self.client.get(self.catalogo(8)).json(), cuentas)

    def test_catalogo_independiente_y_jerarquia(self):
        self.agregar()
        self.assertEqual(self.client.get(self.catalogo(8)).json(), [])
        self.assertEqual(self.client.post(self.catalogo(), json={"cuentas": [cuenta("6011")]}).status_code, 409)
        self.assertEqual(self.client.post(self.catalogo(), json={"cuentas": [cuenta("999")]}).status_code, 400)
        self.assertEqual(self.client.post(self.catalogo(), json={"cuentas": [cuenta("99"), cuenta("999")]}).status_code, 400)
        self.assertFalse(any(c["codigo"] == "99" for c in self.client.get(self.catalogo()).json()))
        self.assertEqual(self.client.post(self.catalogo(), json={"cuentas": [cuenta("99", False), cuenta("999")]}).status_code, 200)
        self.assertEqual(self.client.put(self.catalogo()+"/99", json=cuenta("99", True)).status_code, 400)
        self.assertEqual(self.client.put(self.catalogo()+"/99", json=cuenta("99", False, False)).status_code, 400)
        self.assertEqual(self.client.put(self.catalogo()+"/999", json=cuenta("999", True, False)).status_code, 200)
        self.assertEqual(self.client.put(self.catalogo()+"/99", json=cuenta("99", False, False)).status_code, 200)

    def test_cuenta_por_documento_proveedor_periodo_y_empresa(self):
        self.agregar((7, 8))
        doc2 = dict(DOC, contraparte="20111111111")
        r = self.set_cuenta([DOC, doc2])
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(len(r.json()["clasificaciones"]), 2)
        self.assertEqual(self.set_cuenta([dict(doc2, numero="12", serie="f001", tipo_documento="06")], "6361").status_code, 200)
        rows = self.client.get(self.clasif()).json()["clasificaciones"]
        self.assertEqual({r["contraparte"]: r["cuenta"] for r in rows}, {"20987654321": "6011", "20111111111": "6361"})
        for path in (self.clasif(8), self.clasif(periodo="202611"), self.clasif(libro="rvie")):
            self.assertEqual(self.client.get(path).json()["clasificaciones"], [])
        self.assertEqual(self.client.put(self.catalogo()+"/6011", json=cuenta("6011", False)).status_code, 409)
        self.assertEqual(self.client.put(self.catalogo()+"/6011", json=cuenta("6011", True, False)).status_code, 409)
        self.assertEqual(self.set_cuenta([DOC], None).status_code, 200)
        self.assertEqual(len(self.client.get(self.clasif()).json()["clasificaciones"]), 1)

    def test_valida_lote_sin_guardar_parcial(self):
        self.agregar()
        for docs, codigo in (([DOC, dict(DOC, numero="12")], "6011"),
                             ([DOC, dict(DOC, contraparte="")], "6011"),
                             ([DOC, dict(DOC, numero_final="20")], "6011"),
                             ([DOC], "60"), ([DOC], "999")):
            r = self.set_cuenta(docs, codigo)
            self.assertEqual(r.status_code, 400, r.text)
        self.assertEqual(self.set_cuenta(empresa=8).status_code, 400)
        self.assertEqual(self.set_cuenta(empresa=9).status_code, 400)
        self.assertEqual(self.set_cuenta(periodo="202613").status_code, 422)
        self.assertEqual(self.client.get(self.clasif()).json()["clasificaciones"], [])

    def test_ventas_identidad_no_depende_cliente(self):
        self.agregar()
        r = self.set_cuenta([DOC], "70321", libro="rvie")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.set_cuenta([dict(DOC, contraparte="otro")], "70121", libro="rvie").status_code, 200)
        rows = self.client.get(self.clasif(libro="rvie")).json()["clasificaciones"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["cuenta"], "70121")

    def test_comprobantes_locales_misma_identidad_y_no_modifica_registro(self):
        self.agregar()
        with Session(self.engine) as db:
            for i, periodo, empresa in ((1, PER, 7), (2, None, 7), (3, PER, 8)):
                db.add(Comprobante(id=i, empresa_id=empresa, tipo_operacion="COMPRA", tipo_comprobante="01",
                                  serie="F001", numero="12" if i != 2 else "13",
                                  tipo_documento_contraparte="6", numero_documento_contraparte=DOC["contraparte"],
                                  razon_social_contraparte="PROVEEDOR", periodo_tributario=periodo,
                                  fecha_emision=date(2026, 12, 10), base_gravada=Decimal("100"),
                                  igv=Decimal("18"), importe_total=Decimal("118")))
            db.commit()
        local = self.client.get(f"/api/v1/empresas/7/comprobantes-contables/rce/{PER}").json()
        self.assertEqual(len(local["documentos"]), 1)
        self.assertEqual(local["documentos"][0]["total"], "118.00")
        from backend.app.core.cuentas_contables import identidad_documento
        self.assertEqual(identidad_documento("rce", local["documentos"][0]), identidad_documento("rce", DOC))
        self.assertEqual(self.set_cuenta().status_code, 200)
        vinculos = self.client.get(self.catalogo()+"/comprobantes-asignados").json()["filas"]
        self.assertEqual(vinculos[0]["razon_social"], "PROVEEDOR")
        with Session(self.engine) as db:
            self.assertEqual(db.get(Comprobante, 1).importe_total, Decimal("118"))
            self.assertIsNone(db.get(Comprobante, 1).datos_sire)
            self.assertIsNone(db.get(Comprobante, 2).periodo_tributario)
            self.assertEqual(db.query(ClasificacionContable).count(), 1)

    def test_seguridad_local_y_migracion_protege_datos(self):
        with LocalTestClient(app, authorized=False) as client:
            self.assertEqual(client.get(self.catalogo()).status_code, 401)
            self.assertEqual(client.put(self.clasif(), json={"documentos": [DOC], "cuenta": "6011"}).status_code, 401)
        self.agregar()
        self.set_cuenta()
        migration = import_module("backend.migrations.versions.b7c3e19a5420_plan_contable")
        with self.engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
            with self.assertRaisesRegex(RuntimeError, "existen datos"):
                migration.downgrade()
            self.assertEqual(conn.execute(text("SELECT count(*) FROM empresas")).scalar(), 3)
        self.request.assert_not_called()
