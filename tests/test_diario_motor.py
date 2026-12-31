"""Reglas puras de reconocimiento y Excel local, sin acceso SUNAT/MySQL."""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from pathlib import Path
import unittest

from openpyxl import load_workbook

from backend.app.core.diario import propuesta_ordinaria, huella_json
from desktop.app.services.libro_diario_export import guardar_diario_excel
from desktop.app.services.plan_contable import cuentas_diario_faltantes


def cuenta(codigo, nombre=None):
    return SimpleNamespace(codigo=codigo, nombre=nombre or codigo, activa=True, imputable=True)


def documento(venta=True, **cambios):
    d = dict(id=10, tipo_operacion="VENTA" if venta else "COMPRA", tipo_comprobante="01",
             serie="F001", numero="0007", tipo_documento_contraparte="6", numero_documento_contraparte="20123456789",
             razon_social_contraparte="=2+3", fecha_emision=date(2026,12,10), periodo_tributario="202612",
             codigo_moneda="PEN", origen="MANUAL", datos_sire=None, fuente_sire=None, estado="REGISTRADO",
             base_gravada=Decimal("100"), base_exonerada=Decimal("0"), base_inafecta=Decimal("0"),
             igv=Decimal("18"), isc=Decimal("0"), otros_tributos=Decimal("0"),
             otros_cargos=Decimal("0"), importe_total=Decimal("118"))
    return SimpleNamespace(**(d | cambios))


def preparar(venta=True, **cambios):
    doc = documento(venta, **cambios)
    return propuesta_ordinaria(doc, cuenta("70321" if venta else "6011"), cuenta("1212" if venta else "4212"),
                               cuenta("40111"), date(2026,12,10), "202612", "rvie" if venta else "rce")


class DiarioMotorTests(unittest.TestCase):
    def test_venta_y_compra_cuadradas(self):
        for venta, esperado in ((True, [("1212","118.00","0.00"),("70321","0.00","100.00"),("40111","0.00","18.00")]),
                               (False,[("6011","100.00","0.00"),("40111","18.00","0.00"),("4212","0.00","118.00")])):
            p = preparar(venta)
            self.assertEqual([(l["cuenta_codigo"],l["debe"],l["haber"]) for l in p["lineas"]],esperado)
            self.assertEqual(p["total"],"118.00")
            self.assertEqual(p["documento"]["numero"],"0007")
        self.assertEqual(huella_json(preparar()), huella_json(preparar()))
        self.assertNotEqual(huella_json(preparar()),huella_json(preparar(razon_social_contraparte="CAMBIO")))

    def test_bloquea_no_ordinarios(self):
        for cambios in (dict(tipo_comprobante="07"), dict(codigo_moneda="USD"), dict(estado="OBSERVADO"),
                        dict(otros_tributos=Decimal("1")), dict(importe_total=Decimal("119")),
                        dict(igv=Decimal("-18")), dict(base_gravada=Decimal("0")),
                        dict(fecha_emision=date(2026,12,11))):
            with self.subTest(cambios=cambios), self.assertRaises(ValueError):
                preparar(**cambios)
        with self.assertRaisesRegex(ValueError,"Destino"):
            preparar(False,datos_sire={"destino_rce":"DGNG"})
        campos=[""]*32
        campos[16]="100"
        with self.assertRaisesRegex(ValueError,"destino común"):
            preparar(False,origen="SIRE",fuente_sire={"campos":campos})

    def test_no_infiere_fecha_fuera_del_periodo_ni_cuentas(self):
        doc = documento(False, fecha_emision=date(2026,11,10))
        with self.assertRaises(ValueError):
            propuesta_ordinaria(doc, cuenta("6011"), cuenta("4212"), cuenta("40111"),
                                doc.fecha_emision,"202612","rce")
        p = propuesta_ordinaria(doc, cuenta("6011"), cuenta("4212"), cuenta("40111"),
                                date(2026,12,31),"202612","rce")
        self.assertEqual(p["fecha_contable"],"2026-12-31")
        with self.assertRaises(ValueError):
            propuesta_ordinaria(doc,None,cuenta("4212"),cuenta("40111"),date(2026,12,31),"202612","rce")

    def test_exonerada_sin_igv(self):
        doc=documento(base_gravada=0,base_exonerada=100,igv=0,importe_total=100)
        p=propuesta_ordinaria(doc,cuenta("70321"),cuenta("1212"),None,doc.fecha_emision,"202612","rvie")
        self.assertEqual(len(p["lineas"]),2)

    def test_excel_conserva_texto_y_cuadratura(self):
        p = preparar()
        resultado = {"ruc":"20111111111","periodo":"202612",
                     "asientos":[dict(p,id=8)],"total_debe":"118.00","total_haber":"118.00"}
        with TemporaryDirectory() as temp:
            path=Path(temp)/"diario.xlsx"
            guardar_diario_excel(path,resultado)
            wb=load_workbook(path,read_only=True)
            try:
                ws=wb["Libro Diario"]
                self.assertEqual(ws["F2"].value,"0007")
                self.assertEqual(ws["H2"].data_type,"s")
                self.assertEqual(ws["H2"].value,"=2+3")
                self.assertEqual(sum(ws[f"M{i}"].value for i in range(2,5)),118)
                self.assertEqual(sum(ws[f"N{i}"].value for i in range(2,5)),118)
            finally:
                wb.close()

    def test_plan_solo_agrega_cuentas_faltantes(self):
        faltantes = cuentas_diario_faltantes([{"codigo":"40111"},{"codigo":"12"}])
        self.assertNotIn("40111",{x["codigo"] for x in faltantes})
        self.assertNotIn("12",{x["codigo"] for x in faltantes})
        self.assertIn("1212",{x["codigo"] for x in faltantes})
