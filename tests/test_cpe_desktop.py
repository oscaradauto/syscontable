import os
import threading
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QThreadPool, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QTableWidget
from desktop.app.ui.theme import REVIEW_BG

from desktop.app.services.sunat_api_client import SunatApiError
from desktop.app.views.sunat_workspace_view import SunatWorkspaceView
from desktop.app.views.cpe_batch_dialog import CpeBatchDialog
from desktop.app.services.cpe_batch import leer_lote, CAMPOS


class CpeDesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.api = Mock()
        self.workspace = SunatWorkspaceView(7, "EMPRESA PRUEBA", api_client=self.api)
        self.workspace._show_page(2)
        self.view = self.workspace.cpe_view
        self.assertIs(self.workspace.pages.currentWidget(), self.view)
        for field, value in zip(self.view.inputs, ("20987654321", "f001", "001", "15/12/2026", "118,00")):
            field.setText(value)

    def tearDown(self):
        QThreadPool.globalInstance().waitForDone(5000)
        self.app.processEvents()
        self.workspace.close()
        self.workspace.deleteLater()
        self.app.processEvents()

    def wait_result(self):
        for _ in range(200):
            self.app.processEvents()
            if not self.view.is_busy:
                break
            QTest.qWait(10)
        self.assertFalse(self.view.is_busy)

    def test_consulta_no_bloquea_y_muestra_estados_observaciones(self):
        gate = threading.Event()
        def consult(*args):
            gate.wait(3)
            return {"success": True, "data": {"estadoCp": "1", "estadoRuc": "00",
                       "condDomiRuc": "12", "observaciones": ["Receptor diferente"]}}
        self.api.consultar_validez_cpe.side_effect = consult
        self.addCleanup(gate.set)
        self.view.consult_button.click()
        try:
            self.assertTrue(self.view.is_busy)
            self.assertFalse(self.view.clear_button.isEnabled())
            self.assertFalse(self.workspace.logout_button.isEnabled())
            self.assertTrue(all(not b.isEnabled() for b in self.workspace.nav_buttons))
            self.view.consultar()
        finally:
            gate.set()
        self.wait_result()
        self.api.consultar_validez_cpe.assert_called_once_with(7, {
            "numRuc": "20987654321", "codComp": "01", "numeroSerie": "F001",
            "numero": 1, "fechaEmision": "15/12/2026", "monto": "118.00"})
        self.assertEqual(self.view.estado_cp.text(), "Aceptado (1)")
        self.assertEqual(self.view.condicion.text(), "No habido (12)")
        self.assertIn("Receptor diferente", self.view.observaciones.text())
        self.assertIn("Revisa", self.view.status.text())
        self.assertTrue(self.workspace.logout_button.isEnabled())
        self.view.numero.setText("2")
        self.assertEqual(self.view.estado_cp.text(), "—")

    def test_fecha_autocompleta_separadores_y_rechaza_fecha_imposible(self):
        self.view.fecha.clear()
        self.view.fecha.setCursorPosition(0)
        QTest.keyClicks(self.view.fecha, "15122023")
        self.assertEqual(self.view.fecha.text(), "15/12/2023")
        self.assertTrue(self.view.fecha.hasAcceptableInput())
        self.view.fecha.setText("31/02/2026")
        self.view.consult_button.click()
        self.api.consultar_validez_cpe.assert_not_called()
        self.assertIn("fecha", self.view.status.text())

    def test_lote_muestra_resultados_y_reanuda_solo_pendientes(self):
        dialog = CpeBatchDialog(7, self.api, self.view)
        filas = leer_lote(";".join(CAMPOS) +
            "\n20987654321;01;F001;1;15/12/2026;118.00"
            "\n20987654321;03;B001;2;15/12/2026;20.00"
            "\n20987654321;03;B001;3;15/12/2026;30.00")
        aceptado = {"success": True, "data": {
            "estadoCp": "1", "estadoRuc": "00", "condDomiRuc": "00"}}
        self.api.consultar_validez_cpe.side_effect = [
            aceptado, SunatApiError("HTTP 429"), aceptado,
            {"success": True, "data": {"estadoCp": "0"}}]

        def esperar():
            for _ in range(200):
                self.app.processEvents()
                if not dialog.busy:
                    break
                QTest.qWait(10)
            self.assertFalse(dialog.busy)

        try:
            dialog._mostrar_lote(filas)
            self.assertEqual(dialog.table.rowCount(), 3)
            self.api.consultar_validez_cpe.assert_not_called()
            with patch("desktop.app.services.cpe_batch.PAUSA_SEGUNDOS", 0):
                dialog.start_button.click()
                esperar()
                self.assertEqual(dialog.table.item(0, 7).text(), "Aceptado (1)")
                self.assertEqual(dialog.table.item(1, 6).text(), "Error de consulta")
                self.assertEqual(dialog.table.item(2, 6).text(), "Pendiente")
                self.assertTrue(dialog.export_button.isEnabled())
                self.assertTrue(dialog.start_button.isEnabled())
                dialog.start_button.click()
                esperar()
            self.assertEqual(dialog.table.item(2, 7).text(), "No existe (0)")
            self.assertEqual(dialog.progress.value(), 3)
            self.assertFalse(dialog.start_button.isEnabled())
            self.assertEqual([c.args for c in self.api.consultar_validez_cpe.call_args_list],
                             [(7, filas[0]), (7, filas[1]), (7, filas[1]), (7, filas[2])])
        finally:
            dialog.detener()
            QThreadPool.globalInstance().waitForDone(5000)
            self.app.processEvents()
            dialog.close()
            dialog.deleteLater()

    def test_selector_sire_300_y_procesamiento_automatico_en_3_lotes(self):
        from desktop.app.views.sire_cpe_dialog import SireCpeDialog
        d = dict(tipo="01", serie="F001", tipo_documento="6", contraparte="20987654321",
                 razon_social="PROVEEDOR PRUEBA", fecha_emision="2026-12-15", moneda="PEN", total="118.00")
        docs = [dict(d, numero=str(i+1)) for i in range(300)]
        for i in range(13):
            docs[i]["moneda"] = "USD"
        docs[299]["total"] = "-118.00"
        consulta = SimpleNamespace(libro="rce", ruc="20610190554", documentos=docs,
                                   periodo="202612", origen="PROPUESTA NO PRESENTADA")
        dialog = CpeBatchDialog(7, self.api, self.view)
        selector = SireCpeDialog(consulta, dialog, dialog._recibir_sire)
        try:
            self.assertEqual(len(selector.seleccion), 286)
            self.assertIn("3 lotes automáticos", selector.resumen.text())
            self.assertEqual(selector.table.rowCount(), 100)
            self.assertFalse(bool(selector.table.item(0,0).flags() & Qt.ItemFlag.ItemIsUserCheckable))
            for col in range(selector.table.columnCount()):
                self.assertEqual(selector.table.item(0, col).background().color().name(), REVIEW_BG)
                self.assertNotEqual(selector.table.item(13, col).background().color().name(), REVIEW_BG)
            selector.table.item(13,0).setCheckState(Qt.CheckState.Unchecked)
            self.assertEqual(len(selector.seleccion), 285)
            selector.siguiente.click()
            selector.anterior.click()
            self.assertEqual(selector.table.item(13,0).checkState(), Qt.CheckState.Unchecked)
            selector.todos.click()
            self.assertEqual(len(selector.seleccion), 286)
            selector.filtro.setCurrentIndex(selector.filtro.findData("omitidos"))
            self.assertEqual(selector.table.rowCount(), 14)
            self.assertIn("Moneda distinta", selector.table.item(0,8).text())
            for row in range(14):
                for col in range(selector.table.columnCount()):
                    self.assertEqual(selector.table.item(row, col).background().color().name(), REVIEW_BG)
            selector.cargar.click()
            self.assertEqual(len(dialog.filas), 286)
            self.assertEqual(len(dialog._omitidos), 14)
            self.assertEqual(dialog.omitidos_button.text(), "Ver 14 omitidos")
            def revisar(ventana):
                table = ventana.findChild(QTableWidget)
                self.assertEqual(table.rowCount(), 14)
                self.assertIn("Moneda distinta", table.item(0, 5).text())
                for row in range(14):
                    for col in range(table.columnCount()):
                        self.assertEqual(table.item(row, col).background().color().name(), REVIEW_BG)
                return QDialog.DialogCode.Accepted
            with patch.object(QDialog, "exec", new=revisar):
                dialog._ver_omitidos()
            self.assertIn("3 lotes", dialog.resumen.text())
            self.api.consultar_validez_cpe.assert_not_called()
            self.api.consultar_validez_cpe.return_value = {"success": True, "data": {"estadoCp": "1"}}
            with patch("desktop.app.services.cpe_batch.PAUSA_SEGUNDOS", 0):
                dialog.start_button.click()
                self.assertTrue(QThreadPool.globalInstance().waitForDone(5000))
                self.app.processEvents()
            self.assertFalse(dialog.busy)
            self.assertEqual(dialog.progress.value(), 286)
            self.assertEqual(self.api.consultar_validez_cpe.call_count, 286)
            self.assertEqual(dialog.table.rowCount(), 100)
            dialog.siguiente.click()
            dialog.siguiente.click()
            self.assertEqual(dialog.table.rowCount(), 86)
            self.assertEqual(dialog.table.item(85,6).text(), "Completada")
            self.assertIn("286 consultados", dialog.resumen.text())
        finally:
            selector.close()
            dialog.detener()
            QThreadPool.globalInstance().waitForDone(5000)
            self.app.processEvents()
            dialog.close()
            dialog.deleteLater()

    def test_dato_invalido_no_envia(self):
        self.view.monto.clear()
        self.view.consult_button.click()
        self.api.consultar_validez_cpe.assert_not_called()
        self.assertFalse(self.view.is_busy)
        self.assertIn("importe", self.view.status.text())

    def test_no_confunde_success_false_con_validez_y_limpia(self):
        self.api.consultar_validez_cpe.return_value = {
            "success": False, "message": "Comprobante no consultado", "errorCode": "123"}
        self.view.consult_button.click()
        self.wait_result()
        self.assertIn("123", self.view.status.text())
        self.assertEqual(self.view.estado_cp.text(), "—")
        self.view.clear_button.click()
        self.assertTrue(all(not f.text() for f in self.view.inputs if f is not self.view.fecha))
        self.assertFalse(self.view.fecha.hasAcceptableInput())
        self.assertNotIn("123", self.view.status.text())

    def test_registra_acceso_cpe_por_empresa_sin_reautenticar_sire(self):
        data = {"client_id": "00000000-0000-4000-8000-000000000001",
                "client_secret": "secreto-cpe-ficticio"}
        self.api.configurar_cpe.return_value = {"configurada": True, "client_id": data["client_id"]}
        with patch.object(self.view, "_pedir_credenciales", return_value=data):
            self.view.config_button.click()
            self.assertTrue(self.view.is_busy)
            self.assertFalse(self.view.config_button.isEnabled())
        self.wait_result()
        self.api.configurar_cpe.assert_called_once_with(7, data)
        self.api.probar_conexion.assert_not_called()
        self.api.guardar_configuracion.assert_not_called()
        self.assertIn("validadas y guardadas", self.view.config_status.text())
        self.assertNotIn(data["client_secret"], self.view.config_status.text())
        self.assertTrue(self.view.config_button.isEnabled())

    def test_cancelacion_y_error_de_configuracion_no_bloquean_consulta(self):
        with patch.object(self.view, "_pedir_credenciales", return_value=None):
            self.view.config_button.click()
        self.api.configurar_cpe.assert_not_called()
        data = {"client_id": "00000000-0000-4000-8000-000000000001",
                "client_secret": "secreto-cpe-ficticio"}
        self.api.configurar_cpe.side_effect = SunatApiError("Rechazado: secreto-cpe-ficticio")
        with patch.object(self.view, "_pedir_credenciales", return_value=data):
            self.view.config_button.click()
        self.wait_result()
        self.assertIn("No se guardó", self.view.config_status.text())
        self.assertNotIn(data["client_secret"], self.view.config_status.text())
        self.assertTrue(self.view.consult_button.isEnabled())

    def test_error_recupera_controles(self):
        self.api.consultar_validez_cpe.side_effect = SunatApiError("HTTP 401")
        self.view.consult_button.click()
        self.wait_result()
        self.assertIn("HTTP 401", self.view.status.text())
        self.assertTrue(self.view.consult_button.isEnabled())
        self.assertTrue(self.workspace.logout_button.isEnabled())


if __name__ == "__main__":
    unittest.main()
