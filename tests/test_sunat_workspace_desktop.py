"""Pruebas de navegación y empresa asociada a la sesión del escritorio."""
import os
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QLabel, QTabWidget, QMessageBox
from PySide6.QtTest import QTest

from desktop.app.services.sunat_api_client import SunatApiError
from desktop.app.views.sunat_config_view import SunatConfigView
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
        flags = patch.dict(os.environ, {"SYSCONTABLE_BUZON_LAB": "0",
                                        "SYSCONTABLE_BUZON_FASE2": "0",
                                        "SYSCONTABLE_BUZON_VISIBLE": "0"})
        flags.start()
        self.addCleanup(flags.stop)
        self.api = Mock()
        self.api.listar_empresas.return_value = EMPRESAS
        self.api.listar_cuentas.return_value = []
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
        view.client_secret_input.setText("secreto-prueba")
        view.usuario_sol_input.setText("usuario-prueba")
        view.clave_sol_input.setText("clave-prueba")
        view.test_button.click()

    def test_empresa_registrada_solicita_tres_credenciales(self):
        view = self._connection()
        self.assertEqual(view.client_id_input.text(), "client-test")
        self.assertTrue(view.client_id_input.isReadOnly())
        self.assertEqual(view.client_secret_input.text(), "")
        self.assertFalse(view.client_secret_input.isReadOnly())
        self.assertEqual(view.usuario_sol_input.text(), "")
        self.assertEqual(view.clave_sol_input.text(), "")
        self.assertFalse(view.save_button.isEnabled())
        self._login(view, 7)
        self.api.probar_conexion.assert_called_once_with(7, "sire", {
            "client_secret": "secreto-prueba", "usuario_sol": "usuario-prueba", "clave_sol": "clave-prueba"})
        self.assertEqual(view.client_secret_input.text(), "")
        self.assertEqual(view.usuario_sol_input.text(), "")
        self.assertEqual(view.clave_sol_input.text(), "")

    def test_empresa_nueva_y_cambio_de_empresa_no_reutilizan_datos(self):
        config = self.api.obtener_configuracion.return_value
        self.api.obtener_configuracion.side_effect = lambda empresa: config if empresa == 7 else None
        view = self._connection()
        view.client_secret_input.setText("secreto-uno")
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
        self.assertEqual(view.client_secret_input.text(), "")
        self.assertTrue(view.client_id_input.isReadOnly())
        self.assertFalse(view.client_secret_input.isReadOnly())
        self.assertTrue(view.test_button.isEnabled())

    def test_sin_boton_cambiar_y_tres_campos_obligatorios(self):
        view = self._connection()
        self.assertFalse(hasattr(view, "change_secret_button"))
        inputs = (view.client_secret_input, view.usuario_sol_input, view.clave_sol_input)
        for missing in inputs:
            for field in inputs:
                field.setText("dato-prueba")
            missing.clear()
            with patch.object(QMessageBox, "warning") as warning:
                view.test_button.click()
                warning.assert_called_once()
            self.api.probar_conexion.assert_not_called()

    def test_configuracion_sin_secret_guardado_permite_ingreso_manual(self):
        self.api.obtener_configuracion.return_value["credenciales_configuradas"] = False
        view = self._connection()
        self.assertTrue(view.test_button.isEnabled())
        self.assertFalse(view.save_button.isEnabled())
        self.assertEqual(view.client_secret_input.text(), "")
        self._login(view, 7)
        self.api.probar_conexion.assert_called_once_with(7, "sire", {
            "client_secret": "secreto-prueba", "usuario_sol": "usuario-prueba", "clave_sol": "clave-prueba"})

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
        self.assertEqual(view.client_secret_input.text(), "")
        self.assertEqual(view.usuario_sol_input.text(), "")
        self.assertEqual(view.clave_sol_input.text(), "")

    def test_buzon_no_retiene_credenciales_sin_opt_in(self):
        self.api.probar_conexion.return_value.update(
            estado="conectado", vigencia_segundos=3600)
        with patch.dict(os.environ, {"SYSCONTABLE_BUZON_LAB": "0"}):
            view = self._connection()
        self._login(view, 7)
        self.assertIsNone(view.workspace._preparacion_buzon)

    def test_buzon_preparacion_temporal_solo_tras_sire_y_por_empresa(self):
        self.api.probar_conexion.return_value.update(
            estado="conectado", vigencia_segundos=3600)
        with patch.dict(os.environ, {"SYSCONTABLE_BUZON_LAB": "1"}):
            view = self._connection()
        self._login(view, 7)
        workspace = view.workspace
        self.assertTrue(workspace._vencimiento_buzon.isActive())
        self.assertTrue(all(not field.text() for field in (
            view.client_secret_input, view.usuario_sol_input, view.clave_sol_input)))
        datos = workspace.retirar_credenciales_buzon("20123456789")
        self.assertEqual(datos.empresa_id, 7)
        self.assertEqual(datos.clave_sol, "clave-prueba")
        self.assertFalse(workspace._vencimiento_buzon.isActive())
        with self.assertRaises(ValueError):
            workspace.retirar_credenciales_buzon("20123456789")
        self.assertFalse(any("Buzón" in b.text() for b in workspace.nav_buttons))

    def test_buzon_logout_y_cierre_invalidan_preparacion(self):
        self.api.probar_conexion.return_value.update(
            estado="conectado", vigencia_segundos=3600)
        with patch.dict(os.environ, {"SYSCONTABLE_BUZON_LAB": "1"}):
            view = self._connection()
        self._login(view, 7)
        anterior = view.workspace._preparacion_buzon
        view.workspace.logout_button.click()
        self.assertEqual(anterior.restante_ms(), 0)
        self._login(view, 8)
        nueva = view.workspace._preparacion_buzon
        view.close()
        self.assertEqual(nueva.restante_ms(), 0)

    def test_buzon_conexion_rechazada_no_prepara_acceso(self):
        self.api.probar_conexion.side_effect = SunatApiError("Credenciales rechazadas")
        with patch.dict(os.environ, {"SYSCONTABLE_BUZON_LAB": "1"}):
            view = self._connection()
        with patch.object(QMessageBox, "warning"):
            self._login(view, 7)
        self.assertFalse(hasattr(view, "workspace"))

    def test_buzon_fase2_reutiliza_credenciales_en_trabajador_y_mantiene_sire(self):
        from desktop.app.services.buzon_motor import EventoBuzon, ResultadoBuzon, BandejaBuzon
        self.api.probar_conexion.return_value.update(estado="conectado", vigencia_segundos=3600)
        with patch.dict(os.environ, {"SYSCONTABLE_BUZON_LAB": "1", "SYSCONTABLE_BUZON_FASE2": "1",
                                     "SYSCONTABLE_BUZON_NAVEGADOR": "msedge"}):
            view = self._connection()

        entregas = []
        def simular(credenciales, **kwargs):
            entregas.append((credenciales.empresa_id, credenciales.ruc, credenciales.usuario_sol,
                             credenciales.clave_sol, kwargs["visible"]))
            for i in range(6):
                kwargs["emitir"](EventoBuzon(i, 5, "Hito simulado"))
            return ResultadoBuzon(7, "20123456789", BandejaBuzon(2, (), 1), BandejaBuzon(1, (), 1))

        with patch("desktop.app.services.buzon_worker.consultar_buzon", side_effect=simular), \
             patch.object(QMessageBox, "information") as informacion:
            self._login(view, 7)
            workspace = view.workspace
            self.assertFalse(workspace.buzon_en_curso)
            self.assertEqual(workspace.pages.currentIndex(), 0)
            informacion.assert_not_called()
            self.assertEqual(entregas, [])
            boton = next(b for b in workspace.nav_buttons if "Buzón SUNAT" in b.text())
            boton.click()
            self.assertEqual(workspace.pages.currentIndex(), 10)
            self.assertEqual(boton.objectName(), "navActive")
            for _ in range(200):
                if not workspace.buzon_en_curso:
                    break
                QTest.qWait(10)
            self.assertFalse(workspace.buzon_en_curso)
            informacion.assert_called_once()
        self.assertEqual(entregas, [(7, "20123456789", "usuario-prueba", "clave-prueba", False)])
        self.assertIsNone(workspace._preparacion_buzon)
        self.assertIsNotNone(workspace.resultado_buzon)
        self.assertTrue(any("Buzón" in b.text() for b in workspace.nav_buttons))
        self.assertTrue(workspace.logout_button.isEnabled())
        workspace.logout_button.click()
        self.assertIsNone(workspace.resultado_buzon)
        self.assertFalse(hasattr(view, "workspace"))

    def test_buzon_reset_no_reintenta_hasta_clic_visible(self):
        from desktop.app.services.buzon_motor import (
            EventoBuzon, ResultadoBuzon, BandejaBuzon, MotorBuzonError,
        )
        self.api.probar_conexion.return_value.update(estado="conectado", vigencia_segundos=3600)
        with patch.dict(os.environ, {"SYSCONTABLE_BUZON_LAB": "1", "SYSCONTABLE_BUZON_FASE2": "1"}):
            view = self._connection()
        llamadas = []
        entregas = []
        def simular(credenciales, **kwargs):
            llamadas.append(kwargs["visible"])
            entregas.append(credenciales)
            kwargs["emitir"](EventoBuzon(1, 5, "Abriendo menú SOL"))
            if not kwargs["visible"]:
                raise MotorBuzonError("ERR_CONNECTION_RESET", 1, reintento_visible=True)
            return ResultadoBuzon(7, "20123456789", BandejaBuzon(2, (), 1), BandejaBuzon(1, (), 1))

        with patch("desktop.app.services.buzon_worker.consultar_buzon", side_effect=simular), \
             patch.object(QMessageBox, "warning") as warning, \
             patch.object(QMessageBox, "information") as informacion:
            self._login(view, 7)
            workspace = view.workspace
            warning.assert_not_called()
            self.assertEqual(llamadas, [])
            boton = next(b for b in workspace.nav_buttons if "Buzón SUNAT" in b.text())
            boton.click()
            for _ in range(200):
                if not workspace.buzon_en_curso:
                    break
                QTest.qWait(10)
            self.assertFalse(workspace.buzon_en_curso)
            warning.assert_called_once()
            self.assertEqual(llamadas, [False])
            self.assertIs(workspace._reintento_buzon, entregas[0])
            self.assertFalse(workspace._buzon_reintentar.isHidden())
            # Elegir Resumen y volver al Buzón no vuelve a autenticar.
            workspace.nav_buttons[0].click()
            boton.click()
            self.assertEqual(llamadas, [False])
            workspace._buzon_reintentar.click()
            for _ in range(200):
                if not workspace.buzon_en_curso:
                    break
                QTest.qWait(10)
            self.assertFalse(workspace.buzon_en_curso)
            informacion.assert_called_once()
            self.assertEqual(llamadas, [False, True])
            self.assertIs(entregas[0], entregas[1])
            self.assertEqual(entregas[0].clave_sol, "")
            self.assertIsNone(workspace._reintento_buzon)
            self.assertTrue(workspace._buzon_reintentar.isHidden())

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
        self.assertEqual(view.client_secret_input.text(), "")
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
        self.assertEqual(view.client_secret_input.text(), "")
        self.assertEqual(view.usuario_sol_input.text(), "")
        self.assertEqual(view.clave_sol_input.text(), "")
        self._login(view, 8)
        new_importer = view.workspace.comprobantes_view
        self.assertIsNot(new_importer, importer)
        self.assertEqual(new_importer._company_id(), 8)
        self.assertFalse(new_importer.confirm_button.isEnabled())
        self.assertEqual(new_importer._contenido, b"")
        self.assertEqual(new_importer.table.rowCount(), 0)

    def test_menu_solo_modulos_operativos_y_navegacion_completa(self):
        view = self._connection()
        self._login(view, 7)
        workspace = view.workspace
        names = ["Resumen", "SIRE · RVIE / RCE", "Consulta de CPE",
                 "Comprobantes", "Plan contable", "Libro Diario", "Informes contables", "Cuentas por cobrar", "Cuentas por pagar", "Actualizar sistema"]
        self.assertEqual(len(workspace.nav_buttons), len(names))
        self.assertEqual(workspace.pages.count(), len(names))
        self.assertFalse(hasattr(workspace, "buzon_view"))
        self.assertFalse(any("Buzón" in label.text()
                             for label in workspace.pages.widget(0).findChildren(QLabel)))
        for index, (button, name) in enumerate(zip(workspace.nav_buttons, names)):
            self.assertIn(name, button.text())
            button.click()
            self.assertEqual(workspace.pages.currentIndex(), index)
            self.assertEqual(button.objectName(), "navActive")
            self.assertTrue(all(other.objectName() != "navActive"
                                for other in workspace.nav_buttons if other is not button))
        self.assertIs(workspace.pages.widget(1), workspace.sire_view)
        self.assertIs(workspace.pages.widget(2), workspace.cpe_view)
        self.assertIs(workspace.pages.widget(3), workspace.comprobantes_view)
        self.assertIs(workspace.pages.widget(4), workspace.plan_contable_view)
        self.assertIs(workspace.pages.widget(5), workspace.libro_diario_view)
        self.assertIs(workspace.pages.widget(6), workspace.informes_view)
        self.assertIs(workspace.pages.widget(7), workspace.cobrar_view)
        self.assertIs(workspace.pages.widget(8), workspace.pagar_view)
        self.assertIs(workspace.pages.widget(9), workspace.update_view)
        self.assertFalse(any("Guías de remisión" in button.text() for button in workspace.nav_buttons))
        self.assertTrue(all(not field.text() for field in (
            view.client_secret_input, view.usuario_sol_input, view.clave_sol_input)))
        workspace.logout_button.click()
        self.assertFalse(hasattr(view, "workspace"))
        self.assertIs(view.stack.currentWidget(), view.connection_page)

    def test_ocultar_mostrar_menu_conserva_pantalla_campos_y_espacio(self):
        view = self._connection()
        view.resize(1450, 850)
        view.show()
        self._login(view, 7)
        workspace = view.workspace
        workspace.nav_buttons[2].click()
        self.app.processEvents()
        cpe = workspace.cpe_view
        cpe.ruc.setText("20123456789")
        cpe.serie.setText("F001")
        anterior = workspace.pages.width()
        calls = list(self.api.mock_calls)
        self.assertTrue(workspace.sidebar.isVisible())
        self.assertTrue(workspace.sidebar_toggle.isVisible())
        self.assertTrue(workspace.sidebar_toggle.isChecked())
        self.assertEqual(workspace.sidebar_toggle.accessibleName(), "Ocultar menú lateral")
        workspace.sidebar_toggle.click()
        self.app.processEvents()
        self.assertTrue(workspace.sidebar.isHidden())
        self.assertTrue(workspace.sidebar_toggle.isVisible())
        self.assertFalse(workspace.sidebar_toggle.isChecked())
        self.assertEqual(workspace.sidebar_toggle.toolTip(), "Mostrar menú lateral")
        self.assertGreater(workspace.pages.width(), anterior)
        self.assertIs(workspace.pages.currentWidget(), cpe)
        self.assertEqual(cpe.ruc.text(), "20123456789")
        self.assertEqual(cpe.serie.text(), "F001")
        workspace.sidebar_toggle.click()
        self.app.processEvents()
        self.assertTrue(workspace.sidebar.isVisible())
        self.assertTrue(workspace.sidebar_toggle.isChecked())
        self.assertIs(workspace.pages.currentWidget(), cpe)
        self.assertEqual(workspace.nav_buttons[2].objectName(), "navActive")
        self.assertEqual(workspace.pages.width(), anterior)
        self.assertEqual(self.api.mock_calls, calls)

    def test_menu_visual_disponible_sin_desbloquear_operaciones(self):
        view = self._connection()
        self._login(view, 7)
        workspace = view.workspace
        workspace.nav_buttons[3].click()
        page = workspace.pages.currentWidget()
        importer = workspace.comprobantes_view
        importer._busy = True
        importer.busy_changed.emit(True)
        self.assertTrue(workspace.sidebar_toggle.isEnabled())
        workspace.sidebar_toggle.click()
        self.assertTrue(workspace.sidebar.isHidden())
        self.assertIs(workspace.pages.currentWidget(), page)
        workspace.sidebar_toggle.click()
        self.assertFalse(workspace.sidebar.isHidden())
        self.assertTrue(all(not b.isEnabled() for b in workspace.nav_buttons))
        self.assertFalse(workspace.logout_button.isEnabled())
        self.assertEqual(workspace.nav_buttons[3].objectName(), "navActive")
        importer._busy = False
        importer.busy_changed.emit(False)
        self.assertTrue(all(b.isEnabled() for b in workspace.nav_buttons))
        self.assertTrue(workspace.logout_button.isEnabled())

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
