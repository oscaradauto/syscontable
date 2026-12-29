"""Pruebas de navegación y empresa asociada a la sesión del escritorio."""
import os
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QTabWidget, QMessageBox

from desktop.app.services.sunat_api_client import SunatApiError
from desktop.app.views.sunat_config_view import SunatConfigView, SECRET_GUARDADO
from desktop.app.views.comprobante_import_view import ComprobanteImportView
from desktop.main import SyscontableWindow


EMPRESAS = [
    {"id": 7, "ruc": "20123456789", "razon_social": "EMPRESA A", "activo": True},
    {"id": 8, "ruc": "20111111111", "razon_social": "EMPRESA B", "activo": True},
    {"id": 9, "ruc": "20999999999", "razon_social": "INACTIVA", "activo": False},
]


class WorkspaceDesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.api = Mock()
        self.api.listar_empresas.return_value = EMPRESAS
        self.api.listar_todas_empresas.return_value = EMPRESAS
        self.api.obtener_configuracion.return_value = {
            "client_id": "client-test", "ambiente": "produccion",
            "activo": True, "credenciales_configuradas": True,
        }
        self.api.probar_conexion.return_value = {
            "servicio": "sire", "ambiente": "produccion",
        }
        self.widgets = []

    def tearDown(self):
        for widget in self.widgets:
            widget.close()
            widget.deleteLater()
        self.app.processEvents()

    def _connection(self):
        view = SunatConfigView(api_client=self.api)
        self.widgets.append(view)
        return view

    def _login(self, view, empresa_id):
        view.company_combo.setCurrentIndex(view.company_combo.findData(empresa_id))
        view.usuario_sol_input.setText("usuario-prueba")
        view.clave_sol_input.setText("clave-prueba")
        view.test_button.click()

    def test_empresa_registrada_solo_solicita_sol_y_no_envia_mascara(self):
        view = self._connection()
        self.assertEqual(view.client_id_input.text(), "client-test")
        self.assertTrue(view.client_id_input.isReadOnly())
        self.assertEqual(view.client_secret_input.text(), SECRET_GUARDADO)
        self.assertTrue(view.client_secret_input.isReadOnly())
        self.assertEqual(view.usuario_sol_input.text(), "")
        self.assertEqual(view.clave_sol_input.text(), "")
        self.assertFalse(view.save_button.isEnabled())
        self._login(view, 7)
        self.api.probar_conexion.assert_called_once_with(7, "sire", {
            "usuario_sol": "usuario-prueba", "clave_sol": "clave-prueba"})
        self.assertEqual(view.client_secret_input.text(), SECRET_GUARDADO)
        self.assertEqual(view.usuario_sol_input.text(), "")
        self.assertEqual(view.clave_sol_input.text(), "")

    def test_empresa_nueva_y_cambio_de_empresa_no_reutilizan_datos(self):
        config = self.api.obtener_configuracion.return_value
        self.api.obtener_configuracion.side_effect = lambda empresa: config if empresa == 7 else None
        view = self._connection()
        view.usuario_sol_input.setText("uno")
        view.clave_sol_input.setText("clave-uno")
        view.company_combo.setCurrentIndex(view.company_combo.findData(8))
        self.assertEqual(view.client_id_input.text(), "")
        self.assertEqual(view.client_secret_input.text(), "")
        self.assertEqual(view.usuario_sol_input.text(), "")
        self.assertEqual(view.clave_sol_input.text(), "")
        self.assertFalse(view.client_secret_input.isReadOnly())
        self.assertFalse(view.test_button.isEnabled())
        self.assertTrue(view.save_button.isEnabled())
        view.client_id_input.setText("client-nuevo")
        view.client_secret_input.setText("secreto-nuevo")
        self.api.guardar_configuracion.return_value = dict(config, client_id="client-nuevo")
        with patch.object(QMessageBox, "information"):
            view.save_button.click()
        self.api.guardar_configuracion.assert_called_once_with(8, {
            "client_id": "client-nuevo", "client_secret": "secreto-nuevo", "ambiente": "produccion"})
        self.assertEqual(view.client_secret_input.text(), SECRET_GUARDADO)
        self.assertTrue(view.client_id_input.isReadOnly())
        self.assertTrue(view.client_secret_input.isReadOnly())
        self.assertTrue(view.test_button.isEnabled())

    def test_cambiar_client_secret_requiere_guardar_o_cancelar(self):
        view = self._connection()
        view.change_secret_button.click()
        self.assertFalse(view.client_secret_input.isReadOnly())
        self.assertEqual(view.client_secret_input.text(), "")
        self.assertFalse(view.test_button.isEnabled())
        view.client_secret_input.setText("no-guardar")
        view.change_secret_button.click()
        self.assertEqual(view.client_secret_input.text(), SECRET_GUARDADO)
        self.assertTrue(view.test_button.isEnabled())
        self.api.guardar_configuracion.assert_not_called()
        view.change_secret_button.click()
        view.client_secret_input.setText("rotado")
        self.api.guardar_configuracion.return_value = self.api.obtener_configuracion.return_value
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes), \
             patch.object(QMessageBox, "information"):
            view.save_button.click()
        self.api.guardar_configuracion.assert_called_once_with(7, {
            "client_id": "client-test", "client_secret": "rotado", "ambiente": "produccion"})
        self.assertTrue(view.test_button.isEnabled())
        self.assertTrue(view.client_secret_input.isReadOnly())
        self.assertEqual(view.client_secret_input.text(), SECRET_GUARDADO)

    def test_configuracion_sin_secret_no_permite_login(self):
        self.api.obtener_configuracion.return_value["credenciales_configuradas"] = False
        view = self._connection()
        self.assertFalse(view.test_button.isEnabled())
        self.assertTrue(view.save_button.isEnabled())
        self.assertEqual(view.client_secret_input.text(), "")

    def test_empty_list_and_retry(self):
        self.api.listar_empresas.return_value = []
        view = self._connection()
        self.assertEqual(view.company_combo.count(), 0)
        self.assertIn("No hay empresas activas", view.status_label.text())
        self.assertFalse(view.save_button.isEnabled())
        self.assertFalse(view.test_button.isEnabled())
        self.api.listar_empresas.return_value = EMPRESAS
        view.refresh_button.click()
        self.assertEqual(view.company_combo.count(), 2)
        self.assertTrue(view.test_button.isEnabled())
        self.assertEqual(view.company_combo.findData(9), -1)
        view.company_combo.setCurrentIndex(1)
        view.refresh_button.click()
        self.assertEqual(view.company_combo.currentData(), 8)

    def test_error_loading_clears_stale_company_and_disables_connection(self):
        view = self._connection()
        self.api.listar_empresas.side_effect = SunatApiError("Backend no disponible")
        view.refresh_button.click()
        self.assertEqual(view.company_combo.count(), 0)
        self.assertIn("Backend no disponible", view.status_label.text())
        self.assertFalse(view.save_button.isEnabled())
        self.assertFalse(view.test_button.isEnabled())
        self.assertTrue(view.refresh_button.isEnabled())

    def test_no_access_before_successful_connection(self):
        view = self._connection()
        self.api.probar_conexion.side_effect = SunatApiError("Credenciales rechazadas")
        with patch.object(QMessageBox, "warning"):
            self._login(view, 7)
        self.assertIs(view.stack.currentWidget(), view.connection_page)
        self.assertIsNone(view.findChild(ComprobanteImportView))

    def test_workspace_menu_and_session_isolation(self):
        with patch("desktop.app.views.sunat_config_view.SunatApiClient", return_value=self.api), \
             patch("desktop.app.views.empresas_view.SunatApiClient", return_value=self.api):
            window = SyscontableWindow()
        self.widgets.append(window)
        window.show()
        tabs = window.findChild(QTabWidget)
        view = tabs.widget(0)
        self.assertEqual(tabs.count(), 2)
        self.assertIsNone(window.findChild(ComprobanteImportView))
        self._login(view, 7)
        workspace = view.workspace
        self.assertTrue(tabs.tabBar().isHidden())
        self.assertFalse(tabs.isTabEnabled(1))
        button = next(button for button in workspace.nav_buttons if "Comprobantes" in button.text())
        button.click()
        importer = workspace.comprobantes_view
        self.assertIs(workspace.pages.currentWidget(), importer)
        self.assertEqual(importer._company_id(), 7)
        self.assertIn("EMPRESA A", importer.company_label.text())
        self.assertEqual(view.clave_sol_input.text(), "")
        self.assertEqual(view.client_secret_input.text(), SECRET_GUARDADO)
        self.assertEqual(view.usuario_sol_input.text(), "")
        # El importador no vuelve a cargar ni permite cambiar la empresa.
        self.assertEqual(self.api.listar_empresas.call_count, 1)
        importer._filename = "anterior.csv"
        importer._contenido = b"anterior"
        importer._confirmable = True
        importer._seleccion = {2}
        workspace.logout_button.click()
        self.assertIs(view.stack.currentWidget(), view.connection_page)
        self.assertFalse(tabs.tabBar().isHidden())
        self.assertTrue(tabs.isTabEnabled(1))
        self.assertFalse(hasattr(view, "workspace"))
        self._login(view, 8)
        new_importer = view.workspace.comprobantes_view
        self.assertIsNot(new_importer, importer)
        self.assertEqual(new_importer._company_id(), 8)
        self.assertFalse(new_importer.confirm_button.isEnabled())
        self.assertEqual(new_importer._contenido, b"")
        self.assertEqual(new_importer.table.rowCount(), 0)

    def test_navigation_locked_during_import(self):
        view = self._connection()
        self._login(view, 7)
        workspace = view.workspace
        importer = workspace.comprobantes_view
        importer._busy = True
        importer.busy_changed.emit(True)
        self.assertFalse(workspace.logout_button.isEnabled())
        self.assertTrue(all(not button.isEnabled() for button in workspace.nav_buttons))
        workspace._logout()
        self.assertIs(view.stack.currentWidget(), workspace)
        importer._busy = False
        importer.busy_changed.emit(False)
        self.assertTrue(workspace.logout_button.isEnabled())
        self.assertTrue(all(button.isEnabled() for button in workspace.nav_buttons))
        workspace.logout_button.click()
        self.assertIs(view.stack.currentWidget(), view.connection_page)


if __name__ == "__main__":
    unittest.main()
