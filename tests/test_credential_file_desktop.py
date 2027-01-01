import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from desktop.app.services.credential_file import find_credentials, Credentials
from desktop.app.services.sunat_api_client import SunatApiError
from desktop.app.views.sunat_config_view import SunatConfigView
from tests.test_credential_file import FIRST, SECOND, HEADER


class CredentialFileDesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        flags = patch.dict(os.environ, {"SYSCONTABLE_BUZON_LAB": "0",
                                        "SYSCONTABLE_BUZON_FASE2": "0",
                                        "SYSCONTABLE_BUZON_VISIBLE": "0"})
        flags.start()
        self.addCleanup(flags.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "credenciales.txt"
        self.original = (HEADER + "\n" + FIRST.as_line() + "\n").encode()
        self.path.write_bytes(self.original)
        self.api = Mock()
        self.api.listar_empresas.return_value = [
            {"id": 7, "ruc": FIRST.ruc, "razon_social": "PRUEBA A", "activo": True},
            {"id": 8, "ruc": SECOND.ruc, "razon_social": "PRUEBA B", "activo": True},
        ]
        self.config = {"client_id": FIRST.client_id, "ambiente": "produccion", "activo": True}
        self.api.obtener_configuracion.side_effect = lambda empresa_id: (
            self.config if empresa_id == 7 else None)
        self.api.probar_conexion.return_value = {"servicio": "sire", "ambiente": "produccion"}
        self.view = SunatConfigView(api_client=self.api)

    def tearDown(self):
        self.view.close()
        self.view.deleteLater()
        self.app.processEvents()

    def load_file(self):
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(self.path), "")):
            self.view.load_credentials_button.click()

    def test_load_only_selected_company_without_auth_or_persistence(self):
        self.load_file()
        self.assertEqual(self.view.client_id_input.text(), FIRST.client_id)
        self.assertEqual(self.view.client_secret_input.text(), FIRST.client_secret)
        self.assertEqual(self.view.usuario_sol_input.text(), FIRST.usuario_sol)
        self.assertEqual(self.view.clave_sol_input.text(), FIRST.clave_sol)
        self.assertFalse(self.view.update_credentials_check.isChecked())
        self.api.probar_conexion.assert_not_called()
        self.api.guardar_configuracion.assert_not_called()
        self.assertEqual(self.path.read_bytes(), self.original)
        self.view.company_combo.setCurrentIndex(1)
        self.load_file()
        self.assertEqual(self.view.client_secret_input.text(), "")
        self.assertEqual(self.view.usuario_sol_input.text(), "")
        self.assertEqual(self.view.clave_sol_input.text(), "")
        self.assertIn("No hay credenciales", self.view.status_label.text())

    def test_client_id_mismatch_never_loads_secrets(self):
        self.config["client_id"] = SECOND.client_id
        self.view._on_company_changed(0)
        self.load_file()
        self.assertIn("no coincide", self.view.status_label.text())
        self.assertEqual(self.view.client_secret_input.text(), "")
        self.assertEqual(self.view.client_id_input.text(), SECOND.client_id)
        self.api.guardar_configuracion.assert_not_called()

    def test_new_company_manual_save_then_authenticated_append(self):
        self.view.company_combo.setCurrentIndex(1)
        self.load_file()
        self.view.client_id_input.setText(SECOND.client_id)
        self.view.client_secret_input.setText(SECOND.client_secret)
        self.view.usuario_sol_input.setText(SECOND.usuario_sol)
        self.view.clave_sol_input.setText(SECOND.clave_sol)
        self.view.update_credentials_check.setChecked(True)
        self.api.guardar_configuracion.return_value = dict(self.config, client_id=SECOND.client_id)
        with patch.object(QMessageBox, "information"):
            self.view.save_button.click()
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertEqual(self.view.clave_sol_input.text(), SECOND.clave_sol)
        self.assertTrue(self.view.test_button.isEnabled())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes), \
             patch.object(QMessageBox, "information"):
            self.view.test_button.click()
        self.assertEqual(find_credentials(self.path, SECOND.ruc), SECOND)
        self.assertEqual(find_credentials(self.path, FIRST.ruc), FIRST)
        self.api.probar_conexion.assert_called_once_with(8, "sire", {
            "client_secret": SECOND.client_secret, "usuario_sol": SECOND.usuario_sol,
            "clave_sol": SECOND.clave_sol})
        self.assertEqual(self.view.clave_sol_input.text(), "")
        self.assertFalse(self.view.update_credentials_check.isChecked())

    def test_failed_auth_does_not_update_file(self):
        self.load_file()
        self.view.clave_sol_input.setText("otra-clave-ficticia")
        self.view.update_credentials_check.setChecked(True)
        self.api.probar_conexion.side_effect = SunatApiError("SUNAT rechazó la autenticación")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes), \
             patch.object(QMessageBox, "warning"):
            self.view.test_button.click()
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertEqual(self.view.clave_sol_input.text(), "")

    def test_success_without_opt_in_does_not_update_file(self):
        self.load_file()
        self.view.clave_sol_input.setText("clave-manual-ficticia")
        self.view.test_button.click()
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_cancel_load_preserves_manual_input(self):
        self.view.clave_sol_input.setText("manual")
        with patch.object(QFileDialog, "getOpenFileName", return_value=("", "")):
            self.view.load_credentials_button.click()
        self.assertEqual(self.view.clave_sol_input.text(), "manual")


if __name__ == "__main__":
    unittest.main()
