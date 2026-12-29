import os
from base64 import b64encode
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QThreadPool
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
                        "Abrir borrador JSON", "Historial local", "Operaciones MySQL", "Preparar aceptación",
                        "Revisar preparación", "Ver validaciones", "Vista previa TXT",
                        "Guardar ZIP para validar", "Guardar borrador local", "Requisitos de preparación",
                        "Exportar candidatos CSV", "Ver detalle", "Cerrar"} <= visibles)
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
