"""Navegación y filtros de la consulta de informes contables."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QApplication, QFileDialog

from desktop.app.views.informes_contables_view import InformesContablesView
from tests.test_informes_contables import ejemplo


class InformesContablesDesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.api = Mock()
        self.api.consultar_informes_contables.return_value = ejemplo()
        self.view = InformesContablesView(7, self.api)
        self.view.show()
        self.view.desde.setText("202312")
        self.view.hasta.setText("202312")

    def wait(self):
        self.assertTrue(QThreadPool.globalInstance().waitForDone(5000))
        self.app.processEvents()

    def tearDown(self):
        self.wait()
        self.view.close()
        self.view.deleteLater()
        self.app.processEvents()

    def test_balance_mayor_cartera_y_exportacion(self):
        v = self.view
        self.assertFalse(v.exportar.isEnabled())
        v.consultar.click()
        self.wait()
        self.api.consultar_informes_contables.assert_called_once_with(7,"202312","202312")
        self.assertEqual(v.table.rowCount(), 5)
        self.assertTrue(v.exportar.isEnabled())
        v._detalle(v.table.item(0, 0))
        self.assertEqual(v.vista.currentIndex(), 1)
        self.assertEqual(v.cuenta.currentData(), "1212")
        self.assertEqual(v.table.rowCount(), 1)
        v.vista.setCurrentIndex(2)
        self.assertEqual(v.table.rowCount(), 1)
        v.vista.setCurrentIndex(3)
        self.assertEqual(v.table.rowCount(), 1)
        v.vista.setCurrentIndex(4)
        self.assertEqual(v.table.rowCount(), 8)
        with TemporaryDirectory() as temp:
            path = Path(temp) / "informe.xlsx"
            with patch.object(QFileDialog,"getSaveFileName",return_value=(str(path),"Excel (*.xlsx)")):
                v.exportar.click()
                self.wait()
            self.assertTrue(path.is_file())
        v.hasta.setText("202311")
        self.assertEqual(v.table.rowCount(), 0)
        self.assertFalse(v.consultar.isEnabled())
        self.assertFalse(v.exportar.isEnabled())
        self.api.confirmar_diario.assert_not_called()
        self.api.ejecutar_operacion_sire.assert_not_called()

    def test_respuesta_de_otra_empresa_no_se_muestra_ni_exporta(self):
        self.api.consultar_informes_contables.return_value = dict(ejemplo(), empresa_id=8)
        self.view.consultar.click()
        self.wait()
        self.assertFalse(self.view.exportar.isEnabled())
        self.assertEqual(self.view.table.rowCount(), 0)
        self.assertIn("no corresponde", self.view.message.text())
