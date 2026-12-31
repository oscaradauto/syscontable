"""Cálculos deterministas y exportación local con datos sintéticos."""
from datetime import date
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from backend.app.core.diario import propuesta_ordinaria
from backend.app.core.informes_contables import calcular_informes, validar_rango
from desktop.app.services.informes_contables_export import guardar_informes_excel
from tests.test_diario_motor import cuenta, documento


def asiento(i, venta=True, periodo="202312", base="100", igv="18"):
    fecha = date(int(periodo[:4]), int(periodo[4:]), 15)
    doc = documento(venta, id=i, numero=f"{i:05}", fecha_emision=fecha, periodo_tributario=periodo,
                    base_gravada=Decimal(base), igv=Decimal(igv),
                    importe_total=Decimal(base)+Decimal(igv))
    p = propuesta_ordinaria(doc, cuenta("70321" if venta else "6011"),
                            cuenta("1212" if venta else "4212"), cuenta("40111"),
                            fecha, periodo, "rvie" if venta else "rce")
    return dict(p, id=i)


def ejemplo():
    return dict(calcular_informes([
        asiento(1, periodo="202311"), asiento(2), asiento(3, False),
        asiento(4, periodo="202401")], "202312", "202312"),
        empresa_id=7, ruc="20999999999", desde="202312", hasta="202312", moneda="PEN",
        pendientes_ventas=1, pendientes_compras=2, sin_periodo=3)


class InformesContablesTests(unittest.TestCase):
    def test_saldos_y_cuadratura_con_historial_y_movimientos(self):
        r = ejemplo()
        self.assertEqual(r["asientos_rango"], 2)
        self.assertEqual(r["asientos_anteriores"], 1)
        self.assertTrue(r["cuadrado"])
        t = r["totales"]
        self.assertEqual((t["debe"], t["haber"]), ("236.00", "236.00"))
        self.assertEqual((t["anterior_deudor"], t["anterior_acreedor"]), ("118.00", "118.00"))
        self.assertEqual((t["final_deudor"], t["final_acreedor"]), ("336.00", "336.00"))
        b = {f["cuenta"]: f for f in r["balance"]}
        self.assertEqual(b["1212"]["anterior_deudor"], "118.00")
        self.assertEqual(b["1212"]["final_deudor"], "236.00")
        self.assertEqual(b["40111"]["final_acreedor"], "18.00")
        self.assertEqual(b["4212"]["final_acreedor"], "118.00")
        self.assertEqual(len(r["movimientos"]), 6)
        mayor = [f for f in r["movimientos"] if f["cuenta"] == "40111"]
        self.assertEqual([f["saldo_acreedor"] for f in mayor], ["36.00", "18.00"])
        self.assertEqual({f["asiento_id"] for f in r["movimientos"]}, {2,3})
        self.assertEqual(r["cartera_totales"], {"VENTA":"118.00", "COMPRA":"118.00"})
        self.assertEqual({f["asiento_id"] for f in r["cartera"]}, {2,3})
        # Comprar mercaderías no implica inventario ingresado ni un pago en caja.
        self.assertEqual([f["cuentas"] for f in r["grupos"][:2]], [0,0])
        self.assertEqual(r["grupos"][0]["final"], "0.00")
        self.assertIn("no saldos pendientes", r["alcance"])

    def test_periodo_sin_movimientos_no_borra_saldo_local_anterior(self):
        r = calcular_informes([asiento(1, periodo="202311")], "202312", "202312")
        self.assertEqual(r["asientos_rango"], 0)
        self.assertEqual(r["asientos_anteriores"], 1)
        self.assertEqual(r["movimientos"], [])
        self.assertEqual(r["cartera"], [])
        self.assertEqual(r["totales"]["debe"], "0.00")
        self.assertEqual(r["totales"]["final_deudor"], "118.00")
        self.assertEqual(calcular_informes([], "202312", "202312")["balance"], [])

    def test_rango_valido_y_limite(self):
        validar_rango("202301", "202312")
        validar_rango("202312", "202411")
        for d,h in [("202313","202401"), ("202401","202312"), ("202301","202401"), ("2023","202312")]:
            with self.subTest(d=d,h=h), self.assertRaises(ValueError):
                validar_rango(d,h)

    def test_bloquea_asiento_inconsistente_o_sin_lineas(self):
        a = asiento(1)
        a["lineas"][0]["debe"] = "117.00"
        with self.assertRaisesRegex(ValueError, "#1"):
            calcular_informes([a], "202312", "202312")
        a["lineas"] = []
        with self.assertRaisesRegex(ValueError, "#1"):
            calcular_informes([a], "202312", "202312")

    def test_excel_conserva_todos_los_informes_y_texto_no_ejecutable(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "informes.xlsx"
            guardar_informes_excel(path, ejemplo())
            wb = load_workbook(path, read_only=True)
            try:
                self.assertEqual(wb.sheetnames, ["Resumen", "Balance de comprobación", "Libro Mayor",
                    "Por cobrar reconocidas", "Por pagar reconocidas", "Movimientos por grupo"])
                c = wb["Por cobrar reconocidas"]["F2"]
                self.assertEqual((c.value, c.data_type), ("=2+3", "s"))
                self.assertEqual(wb["Por cobrar reconocidas"]["H2"].value, 118)
                self.assertIn("00002", wb["Por cobrar reconocidas"]["C2"].value)
                # Excel lleva todos los movimientos, no solo la página visible.
                self.assertEqual(len(list(wb["Libro Mayor"].values)), 7)
            finally:
                wb.close()
