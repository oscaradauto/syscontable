"""API real, migración y transacciones locales con SQLite aislado."""
import unittest
from datetime import date
from decimal import Decimal
from importlib import import_module
from unittest.mock import patch

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, DefaultClause, MetaData, text, select, inspect
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.app.core.database import get_db
from backend.app.main import app
from backend.app.models.empresa import Empresa
from backend.app.models.comprobante import Comprobante
from backend.app.models.cuenta_contable import CuentaContable, ClasificacionContable
from backend.app.models.libro_diario import AsientoContable
from tests.local_api_client import LocalTestClient
from desktop.app.services.plan_contable import cuentas_iniciales

PER = "202612"


class DiarioApiTests(unittest.TestCase):
    def setUp(self):
        self.engine=create_engine("sqlite+pysqlite:///:memory:",poolclass=StaticPool,connect_args={"check_same_thread":False})
        self.addCleanup(self.engine.dispose)
        meta=MetaData()
        for model in (Empresa,Comprobante,CuentaContable,ClasificacionContable):
            t=model.__table__.to_metadata(meta)
            if "fecha_actualizacion" in t.c:
                t.c.fecha_actualizacion.server_default=DefaultClause(text("CURRENT_TIMESTAMP"))
        with self.engine.begin() as conn:
            conn.execute(text("PRAGMA foreign_keys=ON"))
            meta.create_all(conn)
            with Operations.context(MigrationContext.configure(conn)):
                mig=import_module("backend.migrations.versions.d2e5a71c9b40_libro_diario_local")
                mig.upgrade()
                mig.upgrade()  # reanudación idempotente de nuevas tablas
            self.assertIn("lineas_asientos_contables",inspect(conn).get_table_names())
        with Session(self.engine) as db:
            db.add_all([Empresa(id=1,ruc="20111111111",razon_social="A",activo=True),
                        Empresa(id=2,ruc="20222222222",razon_social="B",activo=True),
                        Empresa(id=3,ruc="20333333333",razon_social="C",activo=False)])
            db.commit()
            db.add_all([CuentaContable(empresa_id=e,**c) for e in (1,2) for c in cuentas_iniciales()])
            db.commit()

        def session():
            with Session(self.engine) as db:
                yield db
        app.dependency_overrides[get_db]=session
        self.addCleanup(app.dependency_overrides.pop,get_db,None)
        self.client=LocalTestClient(app)
        self.addCleanup(self.client.close)
        p=patch("requests.Session.request",side_effect=AssertionError("SUNAT no permitido"))
        p.start()
        self.addCleanup(p.stop)

    def crear(self, i, *, venta=True, empresa=1, clasificar=True, periodo=PER, fecha=date(2026,12,10), **kw):
        datos=dict(id=i,empresa_id=empresa,tipo_operacion="VENTA" if venta else "COMPRA",tipo_comprobante="01",
                   serie="F001",numero=f"000{i}",tipo_documento_contraparte="6",numero_documento_contraparte="20987654321",
                   razon_social_contraparte="Tercero",periodo_tributario=periodo,fecha_emision=fecha,
                   base_gravada=Decimal("100"),igv=Decimal("18"),importe_total=Decimal("118"),origen="MANUAL")
        with Session(self.engine) as db:
            db.add(Comprobante(**(datos | kw)))
            db.commit()
            if clasificar:
                db.add(ClasificacionContable(empresa_id=empresa,libro="rvie" if venta else "rce",periodo=periodo,
                        tipo="01",serie="F001",numero=str(i),tipo_documento="" if venta else "6",
                        contraparte="" if venta else "20987654321",cuenta_codigo="70321" if venta else "6011"))
                db.commit()

    def url(self,empresa=1,periodo=PER):
        return f"/api/v1/empresas/{empresa}/libro-diario/{periodo}"

    def datos(self,libro="rvie",**kw):
        return dict(libro=libro,cuenta_contrapartida="1212" if libro=="rvie" else "4212",
                    cuenta_igv="40111") | kw

    def preview(self,libro="rvie",empresa=1,**kw):
        r=self.client.post(self.url(empresa)+"/previsualizar",json=self.datos(libro,**kw))
        self.assertEqual(r.status_code,200,r.text)
        return r.json()

    def confirmar(self, result, libro="rvie",empresa=1, **kw):
        seleccion=[{"comprobante_id":f["comprobante_id"],"huella":f["huella"]} for f in result["filas"] if f["estado"]=="LISTO"]
        return self.client.post(self.url(empresa)+"/confirmar",json=self.datos(libro,**kw)|dict(confirmado=True,seleccion=seleccion))

    def test_registro_compra_venta_sin_duplicados_ni_sunat(self):
        self.crear(1)
        self.crear(2,venta=False)
        self.crear(3,empresa=2)
        p=self.preview()
        self.assertEqual(p["listos"],1)
        self.assertEqual(len(p["filas"]),1)
        self.assertEqual(self.client.get(self.url()).json()["asientos"],[])
        r=self.confirmar(p)
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["registrados"],1)
        self.assertEqual(self.confirmar(p).status_code,409)
        p2=self.preview("rce")
        self.assertEqual(self.confirmar(p2,"rce").status_code,200)
        lista=self.client.get(self.url()).json()
        self.assertEqual(len(lista["asientos"]),2)
        self.assertEqual(lista["total_debe"],"236.00")
        self.assertEqual(lista["total_haber"],"236.00")
        self.assertTrue(all(a["cuadrado"] for a in lista["asientos"]))
        self.assertEqual(self.client.get(self.url(2)).json()["asientos"],[])
        self.assertEqual(self.preview()["filas"][0]["estado"],"REGISTRADO")
        self.assertEqual(self.confirmar(p,empresa=2).status_code,409)

    def test_revalida_lote_completo_y_no_sobrescribe(self):
        self.crear(1)
        self.crear(2)
        p=self.preview()
        # Modificar datos antes de confirmar cambia la huella.
        with Session(self.engine) as db:
            doc=db.get(Comprobante,2)
            doc.razon_social_contraparte="Otro nombre"
            db.commit()
        self.assertEqual(self.confirmar(p).status_code,409)
        self.assertEqual(self.client.get(self.url()).json()["asientos"],[])
        p=self.preview()
        self.assertEqual(self.confirmar(p).status_code,200)
        # No modificar origen ni clasificación después de contabilizar.
        url="/api/v1/empresas/1/comprobantes/1"
        self.assertEqual(self.client.patch(url,json={"importe_total":"120.00"}).status_code,409)
        self.assertEqual(self.client.delete(url).status_code,409)
        r=self.client.put(f"/api/v1/empresas/1/clasificacion-contable/rvie/{PER}",
                          json={"documentos":[dict(tipo="01",serie="F001",numero="1")],"cuenta":"70121"})
        self.assertEqual(r.status_code,409,r.text)
        with Session(self.engine) as db:
            self.assertEqual(db.get(Comprobante,1).importe_total,Decimal("118.00"))
            self.assertEqual(db.get(Comprobante,1).estado,"REGISTRADO")

    def test_faltantes_fecha_moneda_cuenta_y_sin_consentimiento(self):
        self.crear(1,clasificar=False)
        self.crear(2,fecha=date(2026,11,10))
        self.crear(3,codigo_moneda="USD")
        self.crear(4)
        self.crear(5,clasificar=False,periodo=None)
        p=self.preview()
        self.assertEqual(p["listos"],1)
        self.assertEqual([f["estado"] for f in p["filas"]],["REVISAR","REVISAR","REVISAR","LISTO"])
        p2=self.preview(fecha_contable="2026-12-31")
        self.assertEqual(p2["listos"],2)
        self.assertEqual(self.client.post(self.url()+"/previsualizar",json=self.datos(cuenta_contrapartida="4212")).status_code,400)
        data=self.datos()|{"seleccion":[{"comprobante_id":4,"huella":p["filas"][3]["huella"]}]}
        self.assertEqual(self.client.post(self.url()+"/confirmar",json=data).status_code,422)
        self.assertEqual(self.client.post(self.url(3)+"/previsualizar",json=self.datos()).status_code,400)
        self.assertEqual(self.client.get(self.url()).json()["asientos"],[])

    def test_informes_contables_empresa_rango_y_cobertura(self):
        self.crear(1, periodo="202611", fecha=date(2026,11,10))
        self.crear(2)
        self.crear(3, venta=False)
        self.crear(4, empresa=2)
        self.crear(5, clasificar=False)
        self.crear(6, periodo=None, clasificar=False)
        # Registrar las cuatro operaciones mediante el flujo existente; ni el
        # nuevo GET ni los tests se comunican con SUNAT.
        for empresa, periodo, libro in ((1,"202611","rvie"), (1,PER,"rvie"),
                                        (1,PER,"rce"), (2,PER,"rvie")):
            url = self.url(empresa, periodo)
            p = self.client.post(url+"/previsualizar", json=self.datos(libro)).json()
            seleccion = [{"comprobante_id":f["comprobante_id"], "huella":f["huella"]}
                         for f in p["filas"] if f["estado"] == "LISTO"]
            r = self.client.post(url+"/confirmar", json=self.datos(libro)|dict(confirmado=True,seleccion=seleccion))
            self.assertEqual(r.status_code, 200, r.text)
        url = "/api/v1/empresas/1/informes-contables"
        r = self.client.get(url, params={"desde":PER, "hasta":PER})
        self.assertEqual(r.status_code, 200, r.text)
        res = r.json()
        self.assertEqual(res["asientos_rango"], 2)
        self.assertEqual(res["asientos_anteriores"], 1)
        self.assertEqual(res["pendientes_ventas"], 1)
        self.assertEqual(res["sin_periodo"], 1)
        self.assertEqual(res["totales"]["debe"], "236.00")
        self.assertEqual(res["totales"]["anterior_deudor"], "118.00")
        self.assertTrue(res["cuadrado"])
        otro = self.client.get(url.replace("/1/", "/2/"), params={"desde":PER,"hasta":PER}).json()
        self.assertEqual(otro["asientos_rango"], 1)
        self.assertEqual(otro["asientos_anteriores"], 0)
        self.assertEqual(otro["pendientes_ventas"], 0)
        self.assertEqual(otro["sin_periodo"], 0)
        self.assertEqual(otro["totales"]["debe"], "118.00")
        self.assertEqual(self.client.get(url, params={"desde":"202511","hasta":PER}).status_code, 400)
        self.assertEqual(self.client.get(url.replace("/1/","/99/"), params={"desde":PER,"hasta":PER}).status_code, 404)
        self.assertEqual(self.client.get(url.replace("/1/","/3/"), params={"desde":PER,"hasta":PER}).status_code, 400)
        with LocalTestClient(app, authorized=False) as client:
            self.assertEqual(client.get(url, params={"desde":PER,"hasta":PER}).status_code, 401)
        # Informe no crea ni modifica asientos.
        self.assertEqual(len(self.client.get(self.url()).json()["asientos"]), 2)
        with patch("backend.app.services.informes_contables_service.MAX_ASIENTOS", 1):
            self.assertEqual(self.client.get(url, params={"desde":PER,"hasta":PER}).status_code, 400)
