"""El buzón se abre solo por acción explícita, sin enviar credenciales."""
import os
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication

from desktop.app.views.buzon_view import BUZON_AYUDA_URL, BUZON_SOL_URL, BuzonView
from desktop.app.views.sunat_workspace_view import SunatWorkspaceView


class BuzonDesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.widgets = []

    def tearDown(self):
        for widget in self.widgets:
            widget.close()
            widget.deleteLater()
        self.app.processEvents()

    def _workspace(self, empresa_id=7, label="20123456789 · EMPRESA A"):
        api = Mock()
        workspace = SunatWorkspaceView(empresa_id, label, api_client=api)
        self.widgets.append(workspace)
        return workspace, api

    def test_menu_y_navegacion_de_todos_los_modulos(self):
        with patch.object(QDesktopServices, "openUrl") as open_url:
            workspace, api = self._workspace()
            api.reset_mock()
            self.assertEqual(len(workspace.nav_buttons), workspace.pages.count())
            for index, button in enumerate(workspace.nav_buttons):
                button.click()
                self.assertEqual(workspace.pages.currentIndex(), index)
                self.assertEqual(button.objectName(), "navActive")
            button = next(b for b in workspace.nav_buttons if "Buzón SUNAT" in b.text())
            button.click()
            self.assertIs(workspace.pages.currentWidget(), workspace.buzon_view)
            self.assertEqual(workspace.buzon_view.empresa_id, 7)
            self.assertIn("EMPRESA A", workspace.buzon_view.company_label.text())
            open_url.assert_not_called()
            api.assert_not_called()
            self.assertEqual(api.mock_calls, [])

    def test_acceso_solo_a_url_oficial_sin_ruc_ni_credenciales(self):
        workspace, api = self._workspace()
        api.reset_mock()
        with patch.object(QDesktopServices, "openUrl", return_value=True) as open_url:
            workspace.buzon_view.open_button.click()
            self.assertEqual(open_url.call_args.args[0].toString(),
                             "https://e-menu.sunat.gob.pe/cl-ti-itmenu/MenuInternet.htm?exe=buzon")
            workspace.buzon_view.help_button.click()
            self.assertEqual(open_url.call_args.args[0].toString(),
                             "https://buzon.sunat.gob.pe/")
            self.assertEqual(open_url.call_count, 2)
        self.assertIn("verifica el RUC", workspace.buzon_view.status_label.text())
        self.assertEqual(api.mock_calls, [])

    def test_aviso_si_no_hay_navegador(self):
        view = BuzonView(7, "EMPRESA A")
        self.widgets.append(view)
        with patch.object(QDesktopServices, "openUrl", return_value=False):
            view.open_button.click()
        self.assertIn("No se pudo abrir", view.status_label.text())
        self.assertIn(BUZON_AYUDA_URL, view.status_label.text())

    def test_nueva_empresa_no_conserva_la_anterior(self):
        original, _ = self._workspace()
        nueva, _ = self._workspace(8, "20111111111 · EMPRESA B")
        self.assertIsNot(original.buzon_view, nueva.buzon_view)
        self.assertEqual(nueva.buzon_view.empresa_id, 8)
        self.assertIn("EMPRESA B", nueva.buzon_view.company_label.text())
        self.assertNotIn("EMPRESA A", nueva.buzon_view.company_label.text())
        self.assertIn("no se sincroniza", nueva.buzon_view.status_label.text())

    def test_constantes_sin_datos_de_la_empresa(self):
        for url in (BUZON_SOL_URL, BUZON_AYUDA_URL):
            self.assertTrue(url.startswith("https://"))
            self.assertNotIn("20123456789", url)


if __name__ == "__main__":
    unittest.main()
