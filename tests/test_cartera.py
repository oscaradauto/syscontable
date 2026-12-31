"""Reglas de liquidación y Excel sin dependencias de MySQL/Qt."""
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from openpyxl import load_workbook
from backend.app.core.cartera import estado_cartera,lineas_liquidacion
from backend.app.core.informes_contables import calcular_informes
from desktop.app.services.cartera_export import guardar_cartera
from tests.test_informes_contables import asiento


def mov(i,monto,reverso=None):
    return SimpleNamespace(id=i,fecha=date(2024,1,i),importe=Decimal(monto),reversion_de_id=reverso,
                            asiento_origen_id=7,cuenta_efectivo="1041",nombre_efectivo="Banco",
                            cuenta_comercial="1212",nombre_comercial="Cliente")


class CarteraCoreTests(unittest.TestCase):
    def test_saldo_y_reversion(self):
        self.assertEqual(estado_cartera("118",[mov(1,"40"),mov(2,"78"),mov(3,"40",1)]),
                         (Decimal("78"),Decimal("40"),{1}))
        for ms in ([mov(1,"119")],[mov(1,"40"),mov(2,"41",1)],
                   [mov(1,"40"),mov(2,"40",1),mov(3,"40",1)]):
            with self.assertRaises(ValueError):
                estado_cartera("118",ms)

    def test_integracion_reportes_comerciales_no_duplica_reconocimiento(self):
        a,b=asiento(1),asiento(2,venta=False)
        eventos=[a,b]
        for i,op,origen,rev in [(1,"COBRO",a,False),(2,"PAGO",b,False),(3,"REVERSO_COBRO",a,True),(4,"REVERSO_PAGO",b,True)]:
            eventos.append(dict(id=f"CP-{i}",periodo="202312",fecha_contable="2023-12-16",
                tipo_operacion=op,documento=origen["documento"],total="40.00",glosa=op,
                lineas=lineas_liquidacion(origen["tipo_operacion"],"40",("1041","Banco"),
                    ("1212" if origen is a else "4212","Comercial"),rev)))
        r=calcular_informes(eventos,"202312","202312")
        self.assertEqual(r["asientos_rango"],6)
        self.assertEqual(len(r["cartera"]),2)
        self.assertEqual(r["cartera_totales"],{"VENTA":"118.00","COMPRA":"118.00"})
        self.assertTrue(r["cuadrado"])
        b={f["cuenta"]:f for f in r["balance"]}
        self.assertEqual(b["1212"]["final_deudor"],"118.00")
        self.assertEqual(b["4212"]["final_acreedor"],"118.00")
        self.assertEqual(b["1041"]["final_deudor"],"0.00")

    def test_exporta_saldo_y_texto_no_formula(self):
        f=dict(tipo="01",serie="F001",numero="001",contraparte="20000000001",razon_social="=1+1",
            fecha_emision="2023-12-15",fecha_contable="2023-12-15",vencimiento=None,cuenta="1212",
            total="118.00",liquidado="40.00",saldo="78.00",estado="PARCIAL",vencido=False,dias_vencido=0)
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"cartera.xlsx"
            guardar_cartera(path,dict(ruc="20000000001",operacion="VENTA",al="2024-01-01"),[f])
            wb=load_workbook(path,read_only=True)
            try:
                self.assertEqual(wb["Cartera"]["C2"].data_type,"s")
                self.assertEqual(wb["Cartera"]["I2"].value,40)
                self.assertEqual(wb["Cartera"]["J2"].value,78)
            finally:
                wb.close()
