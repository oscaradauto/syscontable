import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QDialogButtonBox, QFileDialog, QPushButton
from openpyxl import load_workbook
from desktop.app.views.sire_consulta_dialog import SireConsultaDialog, _ElegirCuenta, COL_CUENTA
from desktop.app.views.plan_contable_view import PlanContableView
from desktop.app.services.sire_descarga import preparar_consulta, guardar_excel
from desktop.app.services.sunat_api_client import SunatApiError
from tests.test_sire_descarga import txt, RUC, PERIODO, TICKET

CUENTAS = [
    {"codigo": "60", "nombre": "Compras", "imputable": False, "activa": True},
    {"codigo": "6011", "nombre": "Mercaderías", "imputable": True, "activa": True},
    {"codigo": "6012", "nombre": "Inactiva", "imputable": True, "activa": False},
]


class PlanDesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.api = Mock()
        self.api.listar_cuentas.return_value = CUENTAS
        self.api.consultar_clasificaciones.return_value = self.result()
        self.widgets = []

    def result(self, rows=None, ruc=RUC):
        return dict(ruc=ruc, libro="rce", periodo=PERIODO, cuentas=CUENTAS, clasificaciones=rows or [])

    def dialog(self, data=None):
        consulta = preparar_consulta("rce", PERIODO, RUC, "REGISTRO PRESENTADO", TICKET,
                                     data or txt("rce")+txt("rce", numero="2"))
        dialog = SireConsultaDialog(consulta, api=self.api, empresa_id=7)
        self.widgets.append(dialog)
        dialog.show()
        self.app.processEvents()
        return dialog

    def tearDown(self):
        for w in self.widgets:
            w.close()
            w.deleteLater()
        self.app.processEvents()

    def test_catalogo_filtra_y_controles_operativos(self):
        v = PlanContableView(7, self.api)
        self.widgets.append(v)
        v.show()
        self.app.processEvents()
        self.assertEqual(v.table.rowCount(), 3)
        self.api.listar_cuentas.assert_called_once_with(7)
        self.assertFalse(any("Cargar cuentas iniciales" in b.text() or "Completar cuentas del diario" in b.text()
                             for b in v.findChildren(QPushButton)))
        self.assertTrue(v.vaciar.isEnabled())
        v.search.setText("mercaderías")
        self.assertEqual(v.table.rowCount(), 1)
        v.table.selectRow(0)
        self.assertTrue(v.editar.isEnabled())
        self.assertTrue(v.eliminar.isEnabled())
        d = _ElegirCuenta(v, CUENTAS, 1)
        self.widgets.append(d)
        self.assertEqual(d.combo.count(), 2)  # Quitar + única cuenta activa imputable
        self.assertFalse(d.actions.button(QDialogButtonBox.StandardButton.Save).isEnabled())
        d.combo.setCurrentIndex(d.combo.findData("6011"))
        self.assertTrue(d.actions.button(QDialogButtonBox.StandardButton.Save).isEnabled())

    def test_plan_vacio_y_plantilla_sin_cuentas(self):
        self.api.listar_cuentas.return_value = []
        v = PlanContableView(7, self.api)
        self.widgets.append(v)
        v.show()
        self.app.processEvents()
        self.assertEqual(v.table.rowCount(), 0)
        self.assertTrue(v.vacio.isVisible())
        self.assertTrue(v.nueva.isEnabled())
        self.assertTrue(v.importar.isEnabled())
        self.assertFalse(v.vaciar.isEnabled())
        self.assertFalse(v.eliminar.isEnabled())
        self.api.agregar_cuentas.assert_not_called()
        with TemporaryDirectory() as temp:
            path = Path(temp) / "plan.csv"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "CSV")):
                v._plantilla()
            self.assertEqual(path.read_text(encoding="utf-8-sig").splitlines(),
                             ["codigo,nombre,imputable,activa"])

    def test_eliminar_cuenta_seleccionada_requiere_confirmacion(self):
        v = PlanContableView(7, self.api)
        self.widgets.append(v)
        v.cargar()
        v.table.selectRow(2)
        self.assertTrue(v.eliminar.isEnabled())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
            v.eliminar.click()
        self.api.eliminar_cuenta.assert_not_called()
        self.api.eliminar_cuenta.return_value = CUENTAS[:2]
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes), \
                patch.object(QMessageBox, "information"):
            v.eliminar.click()
        self.api.eliminar_cuenta.assert_called_once_with(7, CUENTAS[2])
        self.assertEqual(v.table.rowCount(), 2)

    def test_vaciar_requiere_confirmacion(self):
        v = PlanContableView(7, self.api)
        self.widgets.append(v)
        v.cargar()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
            v.vaciar.click()
        self.api.vaciar_plan_contable.assert_not_called()
        self.api.vaciar_plan_contable.return_value = []
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes), \
                patch.object(QMessageBox, "information"):
            v.vaciar.click()
        self.api.vaciar_plan_contable.assert_called_once_with(7, CUENTAS)
        self.assertEqual(v.table.rowCount(), 0)
        self.assertFalse(v.vaciar.isEnabled())

    def test_sire_sin_cuentas_guia_al_usuario(self):
        self.api.consultar_clasificaciones.return_value = dict(self.result(), cuentas=[])
        d = self.dialog()
        d.table.item(0, 0).setCheckState(Qt.CheckState.Checked)
        self.assertFalse(d.asignar_button.isEnabled())
        self.assertFalse(d.asignar_todos.isEnabled())
        self.assertTrue(d.plan_button.isEnabled())
        self.assertIn("Abre Plan contable", d.message.text())

    def test_asignar_y_recuperar_en_excel(self):
        dialog = self.dialog()
        self.assertFalse(dialog.asignar_button.isEnabled())
        dialog.table.item(0, 0).setCheckState(Qt.CheckState.Checked)
        self.assertTrue(dialog.asignar_button.isEnabled())
        documento = {"tipo": "01", "serie": "F001", "numero": "1", "tipo_documento": "6", "contraparte": "20987654321"}
        self.api.asignar_cuenta.return_value = self.result([dict(documento, cuenta="6011")])
        with patch("desktop.app.views.sire_consulta_dialog._ElegirCuenta") as elegir, \
             patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            elegir.return_value.exec.return_value = QDialog.DialogCode.Accepted
            elegir.return_value.combo.currentIndex.return_value = 1
            elegir.return_value.combo.currentData.return_value = "6011"
            dialog.asignar_button.click()
        self.api.asignar_cuenta.assert_called_once_with(7, "rce", PERIODO, [documento], "6011")
        self.assertEqual(dialog.consulta.documentos[0]["cuenta_contable"], "6011")
        self.assertEqual(dialog.table.item(0, COL_CUENTA).text(), "6011")
        self.api.consultar_clasificaciones.return_value = self.result([dict(documento, cuenta="6011")])
        nuevo = self.dialog()
        self.assertEqual(nuevo.consulta.documentos[0]["cuenta_contable"], "6011")
        with TemporaryDirectory() as temp:
            path = Path(temp)/"resultado.xlsx"
            guardar_excel(path, nuevo.consulta)
            wb = load_workbook(path, read_only=True)
            try:
                self.assertEqual(wb["Comprobantes"]["N2"].value, "6011")
                self.assertEqual(wb["Comprobantes"]["N2"].data_type, "s")
            finally:
                wb.close()
        self.api.ejecutar_operacion_sire.assert_not_called()

    def test_sin_datos_validos_no_permite_asignar_pero_exporta(self):
        d = self.dialog(txt("rce")+txt("rce"))
        d.table.item(0, 0).setCheckState(Qt.CheckState.Checked)
        self.assertFalse(d.asignar_button.isEnabled())
        self.assertTrue(d.excel_button.isEnabled())
        self.api.consultar_clasificaciones.return_value = self.result(ruc="20111111111")
        d2 = self.dialog()
        d2.table.item(0, 0).setCheckState(Qt.CheckState.Checked)
        self.assertFalse(d2.asignar_button.isEnabled())
        self.assertIn("No se pudieron consultar", d2.message.text())
        self.api.consultar_clasificaciones.side_effect = SunatApiError("Sin conexión")
        d3 = self.dialog()
        self.assertFalse(d3.asignar_button.isEnabled())
        self.assertTrue(d3.excel_button.isEnabled())
