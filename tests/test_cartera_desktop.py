"""Consultas, filtros y confirmación explícita del escritorio."""
import os
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtCore import QDate,QThreadPool
from PySide6.QtWidgets import QApplication,QMessageBox
from desktop.app.views.cartera_view import CarteraView,MovimientoDialog,fecha_iso


def fila():
    return dict(asiento_id=1,comprobante_id=7,operacion="VENTA",tipo="01",serie="F001",numero="0001",
        contraparte="20000000001",razon_social="Cliente",fecha_emision="2023-12-15",
        fecha_contable="2023-12-15",vencimiento="2023-12-31",vencido=True,dias_vencido=1,
        cuenta="1212",total="118.00",liquidado="40.00",saldo="78.00",estado="PARCIAL",
        version=1,ultima_fecha="2023-12-15")


CUENTAS=[{"codigo":"1041","nombre":"Banco"}]


class CarteraDesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        self.api=Mock()
        self.v=CarteraView(7,self.api,"VENTA")
        self.v.show()
        self.api.consultar_cartera.return_value=dict(empresa_id=7,ruc="20000000001",
            operacion="VENTA",al=fecha_iso(self.v.al),filas=[fila()],cuentas=CUENTAS)

    def wait(self):
        self.assertTrue(QThreadPool.globalInstance().waitForDone(5000))
        self.app.processEvents()

    def tearDown(self):
        self.wait()
        self.v.close()
        self.v.deleteLater()
        self.app.processEvents()

    def test_consulta_filtros_y_sin_escritura_automatica(self):
        self.assertFalse(self.v.registrar.isEnabled())
        self.v.consultar.click()
        self.wait()
        self.assertEqual(self.v.table.rowCount(),1)
        self.v.table.selectRow(0)
        self.assertTrue(self.v.registrar.isEnabled())
        self.assertIn("78.00",self.v.resumen.text())
        self.v.estado.setCurrentIndex(3)
        self.assertEqual(self.v.table.rowCount(),0)
        self.assertFalse(self.v.registrar.isEnabled())
        self.v.estado.setCurrentIndex(2)
        self.assertEqual(self.v.table.rowCount(),1)
        self.v.buscar.setText("NO EXISTE")
        self.assertEqual(self.v.table.rowCount(),0)
        self.v.buscar.clear()
        self.v.al.setDate(QDate.currentDate().addDays(-1))
        self.assertEqual(self.v.table.rowCount(),0)
        self.assertFalse(self.v.registrar.isEnabled())
        self.api.registrar_cartera.assert_not_called()

    def test_confirmacion_importe_y_cuenta(self):
        d=MovimientoDialog(fila(),CUENTAS,True)
        try:
            d.importe.setText("79")
            d._confirmar()
            self.assertIsNone(d.payload)
            d.importe.setText("30.50")
            d.cuenta.setCurrentIndex(1)
            d.referencia.setText("OP-TEST")
            with patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.No):
                d._confirmar()
            self.assertIsNone(d.payload)
            with patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.Yes):
                d._confirmar()
            self.assertEqual(d.payload["importe"],"30.50")
            self.assertEqual(d.payload["cuenta_efectivo"],"1041")
            self.assertEqual(d.payload["version"],1)
            self.assertTrue(d.payload["confirmado"])
            self.api.registrar_cartera.assert_not_called()
        finally:
            d.close()

    def test_rechaza_respuesta_de_otra_empresa(self):
        self.api.consultar_cartera.return_value["empresa_id"]=8
        self.v.consultar.click()
        self.wait()
        self.assertEqual(self.v.table.rowCount(),0)
        self.assertFalse(self.v.registrar.isEnabled())
