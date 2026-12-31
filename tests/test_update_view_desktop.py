import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QMessageBox
from desktop.app.views.update_view import UpdateView


class UpdateViewDesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.view = UpdateView()

    def tearDown(self):
        self.view.close()
        self.view.deleteLater()
        self.app.processEvents()

    def test_progress_known_and_unknown_size(self):
        self.view._set_busy(True, "Descargando")
        self.view._on_progress("download", 32, 100)
        self.assertEqual(self.view.progress_bar.value(), 32)
        self.view._on_progress("download", 32, 0)
        self.assertEqual(self.view.progress_bar.maximum(), 0)
        self.view._on_progress("verify", 100, 100)
        self.assertEqual(self.view.progress_bar.maximum(), 0)
        self.view._on_progress("ready", 100, 100)
        self.assertEqual(self.view.progress_bar.value(), 100)
        self.assertFalse(self.view.check_button.isEnabled())

    def test_failure_resets_progress_and_allows_retry(self):
        self.view._latest_update = {"latest_version": "1.0.5"}
        self.view._set_busy(True, "Descargando")
        with patch.object(QMessageBox, "critical"):
            self.view._on_download_completed(None, "Error de descarga")
        self.assertFalse(self.view.is_busy)
        self.assertTrue(self.view.progress_bar.isHidden())
        self.assertTrue(self.view.install_button.isEnabled())
        self.assertEqual(self.view.status.text(), "Error de descarga")
