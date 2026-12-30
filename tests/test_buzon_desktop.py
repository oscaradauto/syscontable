"""Pruebas sin iniciar sesión en SUNAT ni cargar páginas reales."""
import json
import os
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QWidget

from desktop.app.views.buzon_inbox_dialog import BuzonInboxDialog
from desktop.app.views.buzon_web import BuzonWeb
from desktop.app.views.buzon_view import BUZON_AYUDA_URL, BUZON_SOL_URL, BuzonView
from desktop.app.views.sunat_workspace_view import SunatWorkspaceView
from desktop.app.views.sunat_config_view import SunatConfigView
from desktop.app.services.sunat_api_client import SunatApiError


class FakePortal(QWidget):
    url_changed = Signal(bool)
    loaded = Signal(bool)
    message = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.login = False
        self.open_portal = Mock()
        self.back = Mock()
        self.reload = Mock()
        self.close_session = Mock()
        self.cancel_inbox = Mock()
        self.request_inbox = Mock()
        self.populate = Mock(side_effect=lambda r, u, p, callback: callback("completado"))

    def is_login(self):
        return self.login


class BuzonDesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.widgets = []
        patcher = patch("desktop.app.views.buzon_view.BuzonWeb", FakePortal)
        patcher.start()
        self.addCleanup(patcher.stop)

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

    def _view(self):
        view = BuzonView(7, "20123456789 · EMPRESA A")
        self.widgets.append(view)
        return view

    def _show_login(self, view):
        view.open_button.click()
        portal = view._portal
        portal.login = True
        portal.url_changed.emit(True)
        portal.loaded.emit(True)
        return portal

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
            view = workspace.buzon_view
            self.assertIs(workspace.pages.currentWidget(), view)
            self.assertEqual(view.empresa_id, 7)
            self.assertIn("EMPRESA A", view.company_label.text())
            self.assertIsNone(view._portal)
            open_url.assert_not_called()
            self.assertEqual(api.mock_calls, [])

    def test_portal_embebido_se_abre_solo_al_pulsar(self):
        view = self._view()
        self.assertIsNone(view._portal)
        with patch.object(QDesktopServices, "openUrl") as external:
            view.open_button.click()
            view._portal.open_portal.assert_called_once_with()
            self.assertTrue(view.close_button.isEnabled())
            self.assertFalse(view.fill_button.isEnabled())
            external.assert_not_called()

    def test_consulta_nativa_solo_tras_verificar_la_empresa(self):
        view = self._view()
        self.assertFalse(view.inbox_button.isEnabled())
        portal = self._show_login(view)
        self.assertFalse(view.inbox_button.isEnabled())
        portal.login = False
        portal.loaded.emit(True)
        self.assertTrue(view.inbox_button.isEnabled())
        dialog = BuzonInboxDialog(portal, "20123456789")
        self.widgets.append(dialog)
        self.assertFalse(dialog.search.isEnabled())
        dialog._query(1)
        portal.request_inbox.assert_not_called()
        dialog.confirm.setChecked(True)
        dialog.search.click()
        self.assertEqual(portal.request_inbox.call_args.args[:3], (2, 1, ""))
        cb = portal.request_inbox.call_args.args[3]
        cb(json.dumps({"records": 2, "total": 2, "rows": [{
            "codMensaje": 123, "desAsunto": "<b>Prueba local</b>",
            "fecPublica": "01/11/2026 12:00:00", "cantidadArchAdj": 1,
        }]}), None)
        self.assertEqual(dialog.table.rowCount(), 1)
        self.assertEqual(dialog.table.item(0, 0).text(), "<b>Prueba local</b>")
        self.assertTrue(dialog.next.isEnabled())
        dialog.next.click()
        self.assertEqual(portal.request_inbox.call_args.args[:3], (2, 2, ""))
        late = portal.request_inbox.call_args.args[3]
        dialog.confirm.setChecked(False)
        late('{"records":0,"total":0,"rows":[]}', None)
        self.assertEqual(dialog.table.rowCount(), 0)
        self.assertFalse(dialog.search.isEnabled())
        self.assertEqual(dialog.pagination.text(), "Sin consulta")
        dialog.confirm.setChecked(True)
        dialog.filters.setCurrentIndex(1)
        dialog.subject.setText("prueba")
        dialog.search.click()
        self.assertEqual(portal.request_inbox.call_args.args[:3], (1, 1, "prueba"))
        portal.request_inbox.call_args.args[3](None, "Sesión vencida")
        self.assertEqual(dialog.status.text(), "Sesión vencida")
        dialog.reject()
        portal.cancel_inbox.assert_called()

    def test_transporte_lista_sin_extraer_sesion_y_cancelacion(self):
        # Simular la interfaz Qt del marco, no abrir QWebEngine ni SUNAT.
        class Bridge:
            request_inbox = BuzonWeb.request_inbox
            _poll_inbox = BuzonWeb._poll_inbox
            _finish_inbox = BuzonWeb._finish_inbox
            cancel_inbox = BuzonWeb.cancel_inbox

        frame = Mock()
        frame.isValid.return_value = True
        frame.url.return_value.toString.return_value = (
            "https://ww1.sunat.gob.pe/ol-ti-itvisornoti/visor/"
        )
        bridge = Bridge()
        bridge._closed = False
        bridge._inbox_request = None
        bridge._inbox_timer = Mock()
        bridge._find_inbox_frame = Mock(return_value=frame)
        completed = Mock()
        bridge.request_inbox(2, 1, "", completed)
        self.assertEqual(frame.runJavaScript.call_args.args[1], 1)
        frame.runJavaScript.call_args.args[2]("iniciado")
        bridge._poll_inbox()
        frame.runJavaScript.call_args.args[2]("pendiente")
        completed.assert_not_called()
        bridge._poll_inbox()
        frame.runJavaScript.call_args.args[2]('ok:{"records":0,"total":0,"rows":[]}')
        completed.assert_called_once_with('{"records":0,"total":0,"rows":[]}', None)
        self.assertIsNone(bridge._inbox_request)
        bridge.request_inbox(1, 1, "", completed)
        late = frame.runJavaScript.call_args.args[2]
        bridge.cancel_inbox()
        late("iniciado")
        self.assertIsNone(bridge._inbox_request)
        self.assertEqual(completed.call_count, 1)
        bridge._find_inbox_frame.return_value = None
        bridge.request_inbox(2, 1, "", completed)
        self.assertIn("Buzón SOL", completed.call_args.args[1])

    def test_abrir_bandeja_y_cerrar_al_navegar(self):
        view = self._view()
        portal = self._show_login(view)
        portal.login = False
        portal.loaded.emit(True)
        with patch("desktop.app.views.buzon_view.BuzonInboxDialog") as dialog_class:
            dialog = dialog_class.return_value
            dialog.exec.side_effect = lambda: portal.url_changed.emit(False)
            view.inbox_button.click()
            dialog_class.assert_called_once_with(portal, "20123456789", view)
            dialog.reject.assert_called_once()
            dialog.deleteLater.assert_called_once()
        self.assertIsNone(view._inbox)
        self.assertFalse(view.inbox_button.isEnabled())

    def test_credenciales_solo_en_formulario_y_un_solo_intento(self):
        view = self._view()
        view.set_session_credentials("20123456789", "USUARIO_TEST", "CLAVE_TEST")
        self.assertFalse(view.fill_button.isEnabled())
        portal = self._show_login(view)
        self.assertTrue(view.fill_button.isEnabled())
        view.fill_button.click()
        portal.populate.assert_called_once()
        self.assertEqual(portal.populate.call_args.args[:3],
                         ("20123456789", "USUARIO_TEST", "CLAVE_TEST"))
        self.assertIsNone(view._pending)
        self.assertFalse(view.fill_button.isEnabled())
        view._fill_login()
        self.assertEqual(portal.populate.call_count, 1)
        self.assertIn("Iniciar sesión", view.status_label.text())

    def test_origen_incorrecto_o_ruc_distinto_no_entrega_datos(self):
        view = self._view()
        view.set_session_credentials("20111111111", "USUARIO_TEST", "CLAVE_TEST")
        self.assertIsNone(view._pending)
        self._show_login(view)
        self.assertFalse(view.fill_button.isEnabled())
        view.set_session_credentials("20123456789", "USUARIO_TEST", "CLAVE_TEST")
        portal = view._portal
        portal.login = False
        portal.url_changed.emit(False)
        view._fill_login()
        portal.populate.assert_not_called()

    def test_expiracion_y_cierre_eliminan_datos_web(self):
        view = self._view()
        view.set_session_credentials("20123456789", "TEST", "TEST")
        portal = self._show_login(view)
        view._expires_at = 0
        view._fill_login()
        self.assertIsNone(view._pending)
        portal.populate.assert_not_called()
        view.close_button.click()
        portal.close_session.assert_called_once()
        self.assertIsNone(view._portal)
        self.assertFalse(view.fill_button.isEnabled())
        self.assertTrue(view.open_button.isEnabled())
        view.open_button.click()
        self.assertIsNot(view._portal, portal)
        self.assertIsNone(view._pending)

    def test_formulario_desconocido_no_reintenta(self):
        view = self._view()
        view.set_session_credentials("20123456789", "TEST", "TEST")
        portal = self._show_login(view)
        portal.populate.side_effect = lambda r, u, p, callback: callback("formulario")
        view.fill_button.click()
        self.assertIsNone(view._pending)
        self.assertFalse(view.fill_button.isEnabled())
        self.assertIn("No se pudo reconocer", view.status_label.text())

    def test_acceso_externo_sin_ruc_ni_credenciales(self):
        workspace, api = self._workspace()
        api.reset_mock()
        with patch.object(QDesktopServices, "openUrl", return_value=True) as open_url:
            workspace.buzon_view.external_button.click()
            self.assertEqual(open_url.call_args.args[0].toString(), BUZON_SOL_URL)
            workspace.buzon_view.help_button.click()
            self.assertEqual(open_url.call_args.args[0].toString(), BUZON_AYUDA_URL)
            self.assertEqual(open_url.call_count, 2)
        self.assertIn("Verifica el RUC", workspace.buzon_view.status_label.text())
        self.assertEqual(api.mock_calls, [])

    def test_aviso_si_no_hay_navegador_externo(self):
        view = self._view()
        with patch.object(QDesktopServices, "openUrl", return_value=False):
            view.external_button.click()
        self.assertIn("No se pudo abrir", view.status_label.text())

    def test_nueva_empresa_y_logout_no_conservan_la_anterior(self):
        original, _ = self._workspace()
        original.buzon_view.set_session_credentials("20123456789", "TEST", "TEST")
        portal = self._show_login(original.buzon_view)
        original.logout_button.click()
        portal.close_session.assert_called_once()
        self.assertIsNone(original.buzon_view._pending)
        nueva, _ = self._workspace(8, "20111111111 · EMPRESA B")
        self.assertIsNot(original.buzon_view, nueva.buzon_view)
        self.assertEqual(nueva.buzon_view.empresa_id, 8)
        self.assertIn("EMPRESA B", nueva.buzon_view.company_label.text())
        self.assertNotIn("EMPRESA A", nueva.buzon_view.company_label.text())
        self.assertIsNone(nueva.buzon_view._pending)

    def test_conexion_sire_pasa_solo_sol_despues_de_autenticar(self):
        api = Mock()
        api.listar_empresas.return_value = [
            {"id": 7, "ruc": "20123456789", "razon_social": "EMPRESA A", "activo": True}
        ]
        api.obtener_configuracion.return_value = {
            "client_id": "client-test", "ambiente": "produccion", "activo": True
        }
        api.probar_conexion.return_value = {"servicio": "sire", "ambiente": "produccion"}
        view = SunatConfigView(api_client=api)
        self.widgets.append(view)
        view.usuario_sol_input.setText("USUARIO_TEST")
        view.clave_sol_input.setText("CLAVE_TEST")
        view.client_secret_input.setText("SECRET_API_TEST")
        view.test_button.click()
        self.assertEqual(view.workspace.buzon_view._pending,
                         ("20123456789", "USUARIO_TEST", "CLAVE_TEST"))
        self.assertEqual(view.clave_sol_input.text(), "")
        self.assertEqual(view.client_secret_input.text(), "")
        view.workspace.logout_button.click()
        self.assertFalse(hasattr(view, "workspace"))

    def test_conexion_fallida_no_crea_sesion(self):
        from PySide6.QtWidgets import QMessageBox
        api = Mock()
        api.listar_empresas.return_value = [
            {"id": 7, "ruc": "20123456789", "razon_social": "EMPRESA A", "activo": True}
        ]
        api.obtener_configuracion.return_value = {
            "client_id": "client-test", "ambiente": "produccion", "activo": True
        }
        api.probar_conexion.side_effect = SunatApiError("Error ficticio")
        view = SunatConfigView(api_client=api)
        self.widgets.append(view)
        view.usuario_sol_input.setText("USUARIO_TEST")
        view.clave_sol_input.setText("CLAVE_TEST")
        view.client_secret_input.setText("SECRET_API_TEST")
        with patch.object(QMessageBox, "warning"):
            view.test_button.click()
        self.assertFalse(hasattr(view, "workspace"))
        self.assertEqual(view.clave_sol_input.text(), "")


if __name__ == "__main__":
    unittest.main()
