import os
from base64 import b64encode
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QThreadPool, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from backend.app.services.sire_conciliacion_service import comparar, leer_propuesta
from desktop.app.views.sire_propuesta_view import SirePropuestaDialog, SireRegistroDialog, generar_borrador
from desktop.app.views.sire_periodos_view import SirePeriodosView
from tests.test_sire_conciliacion_service import PERIODO, RUC, TICKET, local, txt, zip_txt


def comparacion():
    docs = leer_propuesta([txt()+txt(numero="2")], "rvie", PERIODO, RUC)
    result = comparar(docs, [local(), local("3", id=3)], "rvie", PERIODO)
    return dict(result, empresa_id=7, libro="rvie", periodo=PERIODO, ruc=RUC)


class BorradorTests(unittest.TestCase):
    def test_tres_estrategias_sin_modificar_comparacion(self):
        comparison = comparacion()
        a = generar_borrador(comparison, "ACEPTAR", "archivo")
        c = generar_borrador(comparison, "COMPLEMENTAR", "archivo")
        r = generar_borrador(comparison, "REEMPLAZAR", "archivo")
        self.assertEqual((len(a["conservar_sunat"]), len(a["candidatos_locales"])), (2, 0))
        self.assertEqual((len(c["conservar_sunat"]), len(c["candidatos_locales"])), (2, 1))
        self.assertEqual((len(r["conservar_sunat"]), len(r["candidatos_locales"])), (0, 2))
        self.assertEqual(c["estado"], "BORRADOR_NO_ENVIADO")
        self.assertEqual(len(comparison["filas"]), 3)


class DesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.api = Mock()
        self.api.solicitar_propuesta_sire.return_value = {"ticket": TICKET, "listo": False}
        self.api.consultar_propuesta_sire.return_value = {"ticket": TICKET, "listo": True,
                                                          "comparacion": comparacion()}
        self.view = SirePropuestaDialog(self.api, 7, "rvie", PERIODO, "No presentado")
        self.view.show()
        self.app.processEvents()

    def tearDown(self):
        QThreadPool.globalInstance().waitForDone(5000)
        self.app.processEvents()
        self.view.close()
        self.view.deleteLater()
        self.app.processEvents()

    def esperar(self):
        for _ in range(100):
            self.app.processEvents()
            if not self.view._busy:
                return
            QTest.qWait(20)
        self.fail("Operación no terminó")

    def test_preparacion_registrada_no_envia_si_deshabilitada(self):
        from PySide6.QtWidgets import QMessageBox
        op = dict(empresa_id=7, libro="rvie", periodo=PERIODO, ruc=RUC, id="op-1",
                  estado="REVISION_PENDIENTE", ticket_revision=TICKET, envio_habilitado=False)
        self.api.preparar_operacion_sire.return_value = op
        self.api.revisar_operacion_sire.return_value = dict(op, estado="LISTO", comparacion=comparacion())
        with patch("desktop.app.views.sire_propuesta_view.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            self.view.prepare_button.click()
            self.esperar()
        self.assertTrue(self.view.review_button.isEnabled())
        self.view.review_button.click()
        self.esperar()
        self.assertEqual(self.view.table.rowCount(), 3)
        self.assertFalse(hasattr(self.view, "send_button"))
        self.view.decision.setCurrentIndex(self.view.decision.findData("COMPLEMENTAR"))
        self.assertTrue(self.view.export_button.isEnabled())
        self.view.ticket.setText("123456")
        self.assertFalse(self.view.review_button.isEnabled())
        self.api.ejecutar_operacion_sire.assert_not_called()

    def test_envio_bloqueado_aun_si_backend_antiguo_lo_anuncia_habilitado(self):
        from desktop.app.services.sunat_api_client import SunatApiClient, SunatApiError
        self.view._show_comparison(comparacion(), "Prueba")
        self.view.decision.setCurrentIndex(self.view.decision.findData("ACEPTAR"))
        self.view._op = dict(estado="LISTO", accion="ACEPTAR", envio_habilitado=True, id="op")
        self.view._buttons()
        self.assertFalse(hasattr(self.view, "send_button"))
        self.view._ejecutar_operacion()
        self.api.ejecutar_operacion_sire.assert_not_called()
        client = SunatApiClient()
        with patch.object(client, "_request") as request, self.assertRaises(SunatApiError):
            client.ejecutar_operacion_sire(7, "rvie", PERIODO, "op", "prueba", "a"*64)
        request.assert_not_called()

    def test_pantalla_solo_consulta_y_preparacion_y_reportes_contextuales(self):
        for libro in ("rvie", "rce"):
            with self.subTest(libro=libro):
                view = SirePropuestaDialog(self.api, 7, libro, PERIODO, "No presentado")
                try:
                    view.show()
                    self.app.processEvents()
                    visibles = {b.text() for b in view.findChildren(QPushButton) if b.isVisible()}
                    self.assertTrue({"Solicitar descarga", "Consultar ticket y comparar", "Abrir TXT / ZIP",
                        "Abrir borrador local", "Historial local", "Preparaciones guardadas", "Preparar aceptación",
                        "Cerrar"} <= visibles)
                    for boton in (view.consulta_button, view.review_button, view.validation_button,
                                  view.preview_button, view.zip_button, view.save_button,
                                  view.preflight_button, view.export_button, view.detail_button):
                        self.assertFalse(boton.isVisible())
                    self.assertFalse(any("envío" in t.lower() or "confirmar" in t.lower()
                                         or "presentar" in t.lower() for t in visibles))
                    self.assertFalse(view.report_button.isVisible())
                    self.assertTrue(any("certificación de envíos reales y presentación definitiva" in l.text()
                                        for l in view.findChildren(QLabel)))
                    view._op = {"estado": "TERMINADO_VERIFICAR", "ticket_operacion": TICKET,
                                "reportes": [{"nombre": "reporte.zip", "tipo": "1"}]}
                    view._buttons()
                    self.assertTrue(view.report_button.isVisible())
                    self.assertTrue(view.report_button.isEnabled())
                    self.assertEqual(view.review_button.text(), "Consultar ticket de operación")
                    view._op = None
                    view._buttons()
                    self.assertFalse(view.report_button.isVisible())
                finally:
                    view.close()
                    view.deleteLater()
                    self.app.processEvents()

    def test_prepara_complemento_y_guarda_zip_sin_envio(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from PySide6.QtWidgets import QMessageBox
        from tests.test_sire_archivo import generar, comp, doc
        a = generar(comp(doc()))
        op = dict(empresa_id=7, libro="rvie", periodo=PERIODO, ruc=RUC, id="op-2",
                  estado="REVISION_PENDIENTE", accion="COMPLEMENTAR", ticket_revision=TICKET,
                  envio_habilitado=False)
        self.api.preparar_operacion_sire.return_value = op
        self.api.revisar_operacion_sire.return_value = dict(op, estado="LISTO",
            comparacion=comparacion(), archivo=a.resumen())
        self.api.descargar_archivo_sire.return_value = dict(a.resumen(),
            archivo_b64=b64encode(a.contenido).decode())
        self.view._show_comparison(comparacion(), "Prueba")
        self.view.decision.setCurrentIndex(self.view.decision.findData("COMPLEMENTAR"))
        self.assertEqual(self.view.prepare_button.text(), "Preparar complemento")
        with patch("desktop.app.views.sire_propuesta_view.QInputDialog.getInt", return_value=(1, True)), \
             patch("desktop.app.views.sire_propuesta_view.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            self.view.prepare_button.click()
            self.esperar()
        self.api.preparar_operacion_sire.assert_called_once_with(7, "rvie", PERIODO, "COMPLEMENTAR", 1)
        self.view.review_button.click()
        self.esperar()
        self.assertTrue(self.view.zip_button.isEnabled())
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / a.nombre
            with patch("desktop.app.views.sire_propuesta_view.QFileDialog.getSaveFileName", return_value=(str(path), "")):
                self.view.zip_button.click()
                self.esperar()
            self.assertEqual(path.read_bytes(), a.contenido)
        self.assertEqual(self.view.table.rowCount(), 3)
        self.assertFalse(hasattr(self.view, "send_button"))
        self.api.ejecutar_operacion_sire.assert_not_called()

    def test_ticket_comparacion_filtro_decision_sin_envio(self):
        self.assertFalse(self.view.save_button.isEnabled())
        self.view.request_button.click()
        self.esperar()
        self.assertEqual(self.view.ticket.text(), TICKET)
        self.assertTrue(self.view.check_button.isEnabled())
        self.view.check_button.click()
        self.esperar()
        self.assertEqual(self.view.table.rowCount(), 3)
        self.view.filter.setCurrentIndex(self.view.filter.findData("SOLO_LOCAL"))
        self.assertEqual(self.view.table.rowCount(), 1)
        self.view.decision.setCurrentIndex(self.view.decision.findData("COMPLEMENTAR"))
        self.assertTrue(self.view.save_button.isEnabled())
        self.assertIn("candidatos locales: 1", self.view.decision_message.text())
        self.api.solicitar_propuesta_sire.assert_called_once_with(7,"rvie",PERIODO)
        self.api.consultar_propuesta_sire.assert_called_once_with(7,"rvie",PERIODO,TICKET)
        self.assertEqual(len(self.api.method_calls), 2)

    def test_cuenta_individual_y_masiva_en_propuesta_y_presentado(self):
        from desktop.app.views.sire_consulta_dialog import SireConsultaDialog, COL_CUENTA
        from desktop.app.services.sire_descarga import preparar_consulta
        from PySide6.QtWidgets import QDialog, QMessageBox
        for libro, origen in (("rvie", "PROPUESTA NO PRESENTADA"), ("rce", "REGISTRO PRESENTADO")):
            consulta = preparar_consulta(libro, PERIODO, RUC, origen, TICKET,
                                         zip_txt(txt(libro) + txt(libro, numero="2")))
            base = {"ruc": RUC, "periodo": PERIODO, "libro": libro,
                    "cuentas": [{"codigo": "70321", "nombre": "Servicios", "activa": True, "imputable": True}],
                    "clasificaciones": []}
            self.api.consultar_clasificaciones.return_value = base
            dialog = SireConsultaDialog(consulta, self.view, api=self.api, empresa_id=7)
            dialog.show()
            self.assertEqual(dialog.table.horizontalHeader().visualIndex(COL_CUENTA), 6)
            self.assertFalse(dialog.contabilizar_button.isEnabled())
            with patch.object(dialog, "_asignar") as asignar:
                dialog._detalle(dialog.table.item(0, COL_CUENTA))
                asignar.assert_called_once_with([0])
                asignar.reset_mock()
                dialog.asignar_todos.click()
                asignar.assert_called_once_with([0, 1])
            dialog.close()

    def test_ticket_listo_espera_click_en_asignar_cuenta(self):
        self.view.abrir_al_terminar = True
        self.view.ticket.setText(TICKET)
        original = zip_txt(txt())
        self.api.consultar_propuesta_sire.return_value = {
            "ticket": TICKET, "listo": True, "comparacion": comparacion(),
            "archivo_b64": b64encode(original).decode()}
        with patch("desktop.app.views.sire_propuesta_view.SireConsultaDialog") as dialog:
            self.view.check_button.click()
            self.esperar()
            dialog.assert_not_called()
            self.assertEqual(self.view.consulta_button.text(), "Asignar cuenta")
            self.assertTrue(self.view.consulta_button.isEnabled())
            self.view.consulta_button.click()
            dialog.return_value.exec.assert_called_once()
            self.assertEqual(dialog.call_args.args[0].paquete, original)
            self.assertTrue(dialog.call_args.kwargs["modo_asignacion"])

    def test_registro_modo_cpe_conserva_callback_al_consultar_ticket(self):
        self.view.close()
        self.view = SireRegistroDialog(self.api, 7, "rce", PERIODO)
        self.view.seleccionar_cpe = Mock()
        self.view.abrir_al_terminar = True
        self.view.modo_cpe()
        self.view.ticket.setText(TICKET)
        self.api.consultar_registro_rce.return_value = {
            "ticket": TICKET, "listo": True, "empresa_id": 7, "periodo": PERIODO,
            "libro": "rce", "ruc": RUC, "archivo_b64": b64encode(zip_txt(txt("rce"))).decode()}
        with patch("desktop.app.views.sire_propuesta_view.SireCpeDialog") as dialog:
            self.view.check_button.click()
            self.esperar()
            self.assertIs(dialog.call_args.args[2], self.view.seleccionar_cpe)

    def test_propuesta_descarga_original_y_exporta_solo_sunat(self):
        original = zip_txt(txt()+txt(numero="2"))
        self.view.ticket.setText(TICKET)
        self.api.consultar_propuesta_sire.return_value = {
            "ticket": TICKET, "listo": True, "comparacion": comparacion(),
            "archivo_b64": b64encode(original).decode(), "extension": "zip"}
        self.view.check_button.click()
        self.esperar()
        self.assertTrue(self.view.consulta_button.isVisible())
        with patch("desktop.app.views.sire_propuesta_view.SireConsultaDialog") as dialog:
            self.view.consulta_button.click()
            consulta = dialog.call_args.args[0]
            self.assertEqual(consulta.paquete, original)
            self.assertEqual(len(consulta.documentos), 2)
            self.assertEqual(consulta.archivos[0].contenido, txt()+txt(numero="2"))
            dialog.return_value.exec.assert_called_once()
        self.view.ticket.setText("202603080000085")
        self.assertFalse(self.view.consulta_button.isVisible())
        self.assertIsNone(self.view._original)
        self.api.ejecutar_operacion_sire.assert_not_called()

    def test_registro_presentado_abre_detalle_y_exporta_sin_comparar(self):
        self.view.close()
        self.view = SireRegistroDialog(self.api, 7, "rce", PERIODO)
        self.view.show()
        self.view.ticket.setText(TICKET)
        original = zip_txt(txt("rce"))
        self.api.consultar_registro_rce.return_value = {
            "ticket": TICKET, "listo": True, "empresa_id": 7, "periodo": PERIODO,
            "libro": "rce", "ruc": RUC, "archivo_b64": b64encode(original).decode()}
        self.assertFalse(self.view.consulta_button.isVisible())
        self.view.check_button.click()
        self.esperar()
        self.assertTrue(self.view.consulta_button.isVisible())
        with patch("desktop.app.views.sire_propuesta_view.SireConsultaDialog") as dialog:
            self.view.consulta_button.click()
            consulta = dialog.call_args.args[0]
            self.assertEqual(consulta.origen, "REGISTRO PRESENTADO")
            self.assertEqual(len(consulta.documentos), 1)
            self.assertEqual(consulta.archivos[0].contenido, txt("rce"))
            dialog.return_value.exec.assert_called_once()
        self.api.consultar_propuesta_sire.assert_not_called()
        self.api.ejecutar_operacion_sire.assert_not_called()

    def test_concepto_pendiente_sin_selector_manual_en_compras_y_ventas(self):
        from desktop.app.services.sire_descarga import preparar_consulta
        from desktop.app.views.sire_consulta_dialog import SireConsultaDialog, COL_CONCEPTO
        for libro in ("rce", "rvie"):
            with self.subTest(libro=libro):
                consulta = preparar_consulta(libro, PERIODO, RUC, "PROPUESTA NO PRESENTADA",
                                             TICKET, zip_txt(txt(libro)))
                dialog = SireConsultaDialog(consulta, self.view)
                try:
                    self.assertEqual(dialog.table.item(0, COL_CONCEPTO).text(), "XML pendiente")
                    self.assertIn("No se encontraron XML", dialog.xml_info.text())
                    self.assertIn("1 por completar", dialog.xml_info.text())
                    self.assertFalse(any("Cargar XML" in b.text() for b in dialog.findChildren(QPushButton)))
                    self.assertFalse(consulta.documentos[0]["concepto"])
                finally:
                    dialog.close()
                    dialog.deleteLater()

    def test_seleccion_300_filas_y_concepto_automatico_del_paquete(self):
        from desktop.app.services.sire_descarga import preparar_consulta, guardar_excel, CAMPOS
        from desktop.app.views.sire_consulta_dialog import SireConsultaDialog, COL_CONCEPTO
        from tests.test_sire_conceptos import xml_cpe, paquete
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from openpyxl import load_workbook
        data = b"".join(txt("rce", numero=str(i + 1)) for i in range(300))
        contenido = paquete(("propuesta.txt", data),
                            ("uno.xml", xml_cpe(numero="1", descripciones=("=1+1",))),
                            ("ultimo.xml", xml_cpe(numero="300", descripciones=("Compra de insumos",))))
        consulta = preparar_consulta("rce", PERIODO, RUC, "PROPUESTA NO PRESENTADA", TICKET, contenido)
        base = {"ruc": RUC, "periodo": PERIODO, "libro": "rce",
                "cuentas": [{"codigo": "6011", "nombre": "Mercaderías", "activa": True, "imputable": True}],
                "clasificaciones": []}
        self.api.consultar_clasificaciones.return_value = base
        dialog = SireConsultaDialog(consulta, self.view, api=self.api, empresa_id=7)
        dialog.show()
        try:
            self.assertEqual(dialog.table.horizontalHeader().visualIndex(COL_CONCEPTO), 7)
            self.assertEqual(dialog.table.rowCount(), 150)
            self.assertEqual(dialog.table.item(0, COL_CONCEPTO).text(), "=1+1")
            self.assertEqual(dialog.table.item(1, COL_CONCEPTO).text(), "XML pendiente")
            self.assertIn("298 por completar", dialog.xml_info.text())
            self.assertIn("2 de 300", dialog.xml_info.text())
            self.assertFalse(dialog.asignar_button.isEnabled())
            self.assertFalse(hasattr(dialog, "xml_button"))
            self.assertFalse(any("Cargar XML" in b.text() for b in dialog.findChildren(QPushButton)))
            dialog.table.item(0, 0).setCheckState(Qt.CheckState.Checked)
            self.assertEqual(dialog.seleccionar_todos.checkState(), Qt.CheckState.PartiallyChecked)
            dialog.next.click()
            dialog.table.item(149, 0).setCheckState(Qt.CheckState.Checked)
            self.assertEqual(dialog._filas_seleccionadas(), [0, 299])
            self.assertEqual(dialog._seleccion_importacion(), {1, 300})
            with patch.object(dialog, "_asignar") as asignar:
                dialog.asignar_button.click()
                asignar.assert_called_once_with([0, 299])
            self.assertEqual(consulta.documentos[0]["concepto"], "=1+1")
            self.assertEqual(consulta.documentos[299]["concepto"], "Compra de insumos")
            self.assertEqual(consulta.documentos[1]["concepto"], "")
            self.assertIn("2 de 300", dialog.xml_info.text())
            dialog.previous.click()
            self.assertEqual(dialog.table.item(0, 0).checkState(), Qt.CheckState.Checked)
            self.assertEqual(dialog.table.item(0, COL_CONCEPTO).text(), "=1+1")
            dialog.seleccionar_todos.click()
            self.assertEqual(len(dialog._filas_seleccionadas()), 300)
            self.assertIn("300 de 300", dialog.seleccion_info.text())
            dialog.next.click()
            self.assertEqual(dialog.table.item(149, 0).checkState(), Qt.CheckState.Checked)
            dialog.selector.setCurrentIndex(1)
            self.assertTrue(dialog.seleccionar_todos.isHidden())
            self.assertEqual(dialog._filas_seleccionadas(), [])
            dialog.selector.setCurrentIndex(0)
            self.assertEqual(len(dialog._filas_seleccionadas()), 300)
            dialog.seleccionar_todos.click()
            self.assertEqual(dialog._filas_seleccionadas(), [])
            with TemporaryDirectory() as folder:
                path = Path(folder) / "consulta.xlsx"
                guardar_excel(path, consulta)
                wb = load_workbook(path, read_only=True)
                try:
                    cell = wb["Comprobantes"].cell(2, CAMPOS.index("concepto") + 1)
                    self.assertEqual(cell.value, "=1+1")
                    self.assertEqual(cell.data_type, "s")
                finally:
                    wb.close()
            self.api.asignar_cuenta.assert_not_called()
            self.api.ejecutar_operacion_sire.assert_not_called()
        finally:
            QThreadPool.globalInstance().waitForDone(5000)
            self.app.processEvents()
            dialog.close()
            dialog.deleteLater()

    def test_vista_sire_resalta_filas_con_observaciones(self):
        from desktop.app.services.sire_descarga import preparar_consulta
        from desktop.app.views.sire_consulta_dialog import SireConsultaDialog
        from desktop.app.ui.theme import REVIEW_BG
        consulta = preparar_consulta("rvie", PERIODO, RUC, "PROPUESTA NO PRESENTADA", TICKET,
                                    zip_txt(txt()+txt(numero="2")))
        consulta.documentos[0]["observaciones"] = ["Revisar importe"]
        consulta.documentos[1]["observaciones"] = []
        dialog = SireConsultaDialog(consulta, self.view)
        try:
            self.assertIn("ámbar", dialog.summary.text())
            for col in range(dialog.table.columnCount()):
                self.assertEqual(dialog.table.item(0, col).background().color().name(), REVIEW_BG)
                self.assertNotEqual(dialog.table.item(1, col).background().color().name(), REVIEW_BG)
                self.assertIn("Revisar importe", dialog.table.item(0, col).toolTip())
        finally:
            dialog.close()
            dialog.deleteLater()

    def test_vista_descarga_excel_y_txt_desde_controles(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from desktop.app.services.sire_descarga import preparar_consulta
        from desktop.app.views.sire_consulta_dialog import SireConsultaDialog
        from openpyxl import load_workbook
        data = txt()+txt(numero="2")
        consulta = preparar_consulta("rvie", PERIODO, RUC, "PROPUESTA NO PRESENTADA", TICKET, zip_txt(data))
        dialog = SireConsultaDialog(consulta, self.view)
        dialog.show()
        try:
            self.assertEqual(dialog.table.rowCount(), 2)
            self.assertTrue(dialog.txt_button.isVisible())
            self.assertTrue(dialog.zip_button.isVisible())
            with TemporaryDirectory() as tmp:
                txtpath = Path(tmp) / "original.txt"
                with patch("desktop.app.views.sire_consulta_dialog.QFileDialog.getSaveFileName", return_value=(str(txtpath), "")):
                    dialog.txt_button.click()
                self.assertEqual(txtpath.read_bytes(), data)
                excel = Path(tmp) / "resultado.xlsx"
                with patch("desktop.app.views.sire_consulta_dialog.QFileDialog.getSaveFileName", return_value=(str(excel), "")):
                    dialog.excel_button.click()
                    for _ in range(200):
                        self.app.processEvents()
                        if dialog._task is None:
                            break
                        QTest.qWait(20)
                self.assertIsNone(dialog._task)
                self.assertIn("Excel guardado", dialog.message.text())
                wb = load_workbook(excel, read_only=True)
                try:
                    self.assertEqual(len(list(wb["Comprobantes"].values)), 3)
                finally:
                    wb.close()
        finally:
            QThreadPool.globalInstance().waitForDone(5000)
            self.app.processEvents()
            dialog.close()
            dialog.deleteLater()

    def test_ticket_pendiente_y_comparacion_de_otra_empresa(self):
        self.view.ticket.setText(TICKET)
        self.api.consultar_propuesta_sire.return_value = {"ticket": TICKET, "listo": False, "estado": "En proceso"}
        self.view.check_button.click()
        self.esperar()
        self.assertIn("En proceso", self.view.message.text())
        self.assertFalse(self.view.save_button.isEnabled())
        self.api.consultar_propuesta_sire.return_value = {"ticket": TICKET, "listo": True,
                                                         "comparacion": dict(comparacion(), empresa_id=9)}
        self.view.check_button.click()
        self.esperar()
        self.assertIn("no corresponde", self.view.message.text())
        self.assertEqual(self.view.table.rowCount(), 0)

    def test_periodos_abre_libro_y_mes_seleccionado(self):
        view = SirePeriodosView(7, self.api)
        self.api.consultar_periodos_sire.return_value = [{"numEjercicio":"2026","lisPeriodos":[
            {"perTributario":PERIODO,"codEstado":"03","desEstado":"No Presentado"}
        ]}]
        view.sire_button.click()
        for _ in range(100):
            self.app.processEvents()
            if not view.is_busy:
                break
            QTest.qWait(20)
        self.assertTrue(view.propuesta_button.isEnabled())
        with patch("desktop.app.views.sire_periodos_view.SirePropuestaDialog") as dialog:
            view.propuesta_button.click()
            dialog.assert_called_once_with(self.api, 7,"rvie",PERIODO,"No Presentado",view)
            dialog.return_value.exec.assert_called_once()
        view.deleteLater()

    def test_periodo_presentado_abre_registro_y_no_propuesta(self):
        view = SirePeriodosView(7, self.api)
        self.api.consultar_periodos_sire.return_value = [{"numEjercicio":"2026","lisPeriodos":[
            {"perTributario":PERIODO,"codEstado":"01","desEstado":"Presentado"}
        ]}]
        view.sire_button.click()
        for _ in range(100):
            self.app.processEvents()
            if not view.is_busy:
                break
            QTest.qWait(20)
        self.assertEqual(view.propuesta_button.text(), "Consultar registro presentado")
        with patch("desktop.app.views.sire_periodos_view.SireRegistroDialog") as registro, \
                patch("desktop.app.views.sire_periodos_view.SirePropuestaDialog") as propuesta:
            view.propuesta_button.click()
            registro.assert_called_once_with(self.api, 7,"rvie",PERIODO,view)
            propuesta.assert_not_called()
        view.deleteLater()

    def test_descarga_presentada_se_comporta_como_solo_lectura(self):
        self.view.close()
        self.view = SireRegistroDialog(self.api, 7, "rvie", PERIODO)
        self.api.solicitar_registro_rvie.return_value = {"ticket": TICKET, "listo": False}
        self.api.consultar_registro_rvie.return_value = {"ticket": TICKET, "listo": True,
            "empresa_id": 7, "periodo": PERIODO, "archivo_b64": b64encode(zip_txt(b"registro")).decode()}
        self.view.request_button.click()
        self.esperar()
        self.assertEqual(self.view.ticket.text(), TICKET)
        self.view.check_button.click()
        self.esperar()
        self.assertTrue(self.view.save_button.isEnabled())
        self.assertFalse(hasattr(self.view, "decision"))
        self.api.solicitar_propuesta_sire.assert_not_called()
        self.api.consultar_propuesta_sire.assert_not_called()
        self.view.ticket.setText("202603080000085")
        self.assertFalse(self.view.save_button.isEnabled())

    def test_recupera_borrador_v1_sin_nueva_consulta_sunat(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        data = generar_borrador(comparacion(), "COMPLEMENTAR", "archivo anterior")
        data.pop("fecha_comparacion_utc")
        self.api.obtener_empresa.return_value = {"id": 7, "ruc": RUC, "activo": True}
        with TemporaryDirectory() as tmp:
            file = Path(tmp) / "borrador.json"
            file.write_text(json.dumps(data), encoding="utf-8")
            with patch("desktop.app.views.sire_propuesta_view.QFileDialog.getOpenFileName",
                       return_value=(str(file), "")):
                self.view.resume_button.click()
                self.esperar()
        self.assertEqual(self.view.table.rowCount(), 3)
        self.assertEqual(self.view.decision.currentData(), "COMPLEMENTAR")
        self.assertIn("instantánea", self.view.message.text())
        self.assertTrue(self.view.preflight_button.isEnabled())
        self.assertTrue(self.view.save_button.isEnabled())
        self.assertEqual(self.view._comparison["fecha_comparacion_utc"], data["fecha_revision_utc"])
        with patch("desktop.app.views.sire_propuesta_view.QMessageBox.information") as info:
            self.view.preflight_button.click()
            self.assertIn("borrador", info.call_args.args[2])
        self.api.obtener_empresa.assert_called_once_with(7)
        self.assertEqual(len(self.api.method_calls), 1)

    def test_descarga_registro_rce_presentado(self):
        self.view.close()
        self.view = SireRegistroDialog(self.api, 7, "rce", PERIODO)
        self.view.moneda.setCurrentIndex(self.view.moneda.findData("USD"))
        self.api.solicitar_registro_rce.return_value = {"ticket": TICKET, "listo": False}
        self.api.consultar_registro_rce.return_value = {"ticket": TICKET, "listo": True, "libro": "rce",
            "empresa_id": 7, "periodo": PERIODO, "archivo_b64": b64encode(zip_txt(b"registro RCE")).decode()}
        self.assertFalse(self.view.save_button.isEnabled())
        self.view.request_button.click()
        self.esperar()
        self.api.solicitar_registro_rce.assert_called_once_with(7, PERIODO, "USD")
        self.view.check_button.click()
        self.esperar()
        self.assertTrue(self.view.save_button.isEnabled())
        self.api.consultar_registro_rce.assert_called_once_with(7, PERIODO, TICKET)
        self.api.solicitar_propuesta_sire.assert_not_called()
