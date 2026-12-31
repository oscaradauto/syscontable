"""Controles del Diario: no se registra sin revisión y confirmación."""
import os
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QApplication, QMessageBox

from desktop.app.services.plan_contable import cuentas_iniciales
from desktop.app.views.libro_diario_view import DiarioPrepararDialog, LibroDiarioView
from tests.test_diario_motor import preparar


class DiarioDesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        self.api=Mock()
        self.api.listar_cuentas.return_value=cuentas_iniciales()
        p=preparar()
        d=p["documento"]
        self.api.preparar_diario.return_value={
            "empresa_id":7,"ruc":"20111111111","periodo":"202612","libro":"rvie","listos":1,
            "filas":[dict(comprobante_id=10,tipo=d["tipo"],serie=d["serie"],numero=d["numero"],
                contraparte=d["contraparte"],razon_social=d["razon_social"],fecha_emision=d["fecha_emision"],
                total=p["total"],moneda="PEN",cuenta_principal="70321",estado="LISTO",detalle="Cuadrado",
                huella="a"*64,propuesta=p,asiento_id=None)]
        }
        self.api.confirmar_diario.return_value={"registrados":1,"asientos":[8]}
        self.api.consultar_libro_diario.return_value={
            "empresa_id":7,"ruc":"20111111111","periodo":"202612","asientos":[dict(p,id=8,cuadrado=True)],
            "total_debe":"118.00","total_haber":"118.00"
        }
        self.widgets=[]

    def wait(self):
        self.assertTrue(QThreadPool.globalInstance().waitForDone(5000))
        self.app.processEvents()

    def tearDown(self):
        self.wait()
        for w in self.widgets:
            w.close()
            w.deleteLater()
        self.app.processEvents()

    def test_preparar_seleccionar_confirmar(self):
        d=DiarioPrepararDialog(7,"202612",self.api)
        self.widgets.append(d)
        d.show()
        self.assertFalse(d.preview.isEnabled())
        d.libro.setCurrentIndex(d.libro.findData("rvie"))
        d.contra.setCurrentIndex(d.contra.findData("1212"))
        d.igv.setCurrentIndex(d.igv.findData("40111"))
        self.assertTrue(d.preview.isEnabled())
        d.preview.click()
        self.wait()
        self.assertEqual(d.table.rowCount(),1)
        self.assertFalse(d.save.isEnabled())
        d.todos.click()
        self.assertFalse(d.save.isEnabled())
        d.revisado.setChecked(True)
        with patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.No):
            d.save.click()
        self.api.confirmar_diario.assert_not_called()
        with patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.Yes):
            d.save.click()
            self.wait()
        self.assertEqual(d.registrados,1)
        self.api.confirmar_diario.assert_called_once_with(7,"202612",{
            "libro":"rvie","cuenta_contrapartida":"1212","cuenta_igv":"40111","fecha_contable":None,
            "confirmado":True,"seleccion":[{"comprobante_id":10,"huella":"a"*64}]})
        self.api.ejecutar_operacion_sire.assert_not_called()

    def test_consulta_y_cambio_de_periodo_limpia_exportacion(self):
        v=LibroDiarioView(7,self.api)
        self.widgets.append(v)
        v.show()
        v.periodo.setText("202612")
        self.assertFalse(v.exportar.isEnabled())
        v.consultar.click()
        self.wait()
        self.assertEqual(v.table.rowCount(),3)
        self.assertTrue(v.exportar.isEnabled())
        v.periodo.setText("202611")
        self.assertEqual(v.table.rowCount(),0)
        self.assertFalse(v.exportar.isEnabled())
