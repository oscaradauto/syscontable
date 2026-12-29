"""Pruebas de flujo real de preparación en SQLite y escritorio sin red."""
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QThreadPool
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from backend.app.core.config import settings
from desktop.app.services.sire_archivo_local import inspeccionar_archivo
from desktop.app.services.sire_laboratorio import EMPRESA_ID, PERIODO, SireLaboratorio
from desktop.app.services.sunat_api_client import SunatApiError
from desktop.app.views.sire_propuesta_view import SirePropuestaDialog


class LaboratorioTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(patch.stopall)
        patch("pathlib.Path.home", return_value=Path(self.tmp.name)).start()
        self.http = patch("requests.sessions.Session.request", side_effect=AssertionError("Red prohibida")).start()
        patch.object(settings, "SIRE_ENVIO_HABILITADO", True).start()
        patch.object(settings, "SIRE_CARGA_HABILITADA", True).start()

    def lab(self, libro, escenario="valido"):
        lab = SireLaboratorio(libro, escenario)
        self.addCleanup(lab.close)
        return lab

    def preparar(self, lab, accion):
        ctx = (EMPRESA_ID, lab.libro, PERIODO)
        op = lab.preparar_operacion_sire(*ctx, accion, 1)
        self.assertEqual(op["estado"], "REVISION_PENDIENTE")
        self.assertEqual(lab.revisar_operacion_sire(*ctx, op["id"])["estado"], "REVISION_PENDIENTE")
        return ctx, lab.revisar_operacion_sire(*ctx, op["id"])

    def test_ambos_libros_y_acciones_con_motor_real_y_sin_red(self):
        for libro in ("rvie", "rce"):
            lab = self.lab(libro)
            for accion, cantidad in (("ACEPTAR", None), ("COMPLEMENTAR", 1), ("REEMPLAZAR", 2)):
                with self.subTest(libro=libro, accion=accion):
                    ctx, op = self.preparar(lab, accion)
                    self.assertEqual(op["estado"], "LISTO")
                    self.assertFalse(op["envio_habilitado"])
                    self.assertEqual(op["comparacion"]["conteos"]["COINCIDE"], 1)
                    self.assertEqual(op["comparacion"]["conteos"]["SOLO_LOCAL"], 1)
                    self.assertEqual(op["comparacion"]["conteos"]["SOLO_SUNAT"], 1)
                    self.assertEqual(lab.eventos_operacion_sire(*ctx, op["id"])[-1]["estado"], "LISTO")
                    if cantidad is not None:
                        a = op["archivo"]
                        self.assertEqual(a["cantidad"], cantidad)
                        v = inspeccionar_archivo(lab.descargar_archivo_sire(*ctx, op["id"]), a)
                        self.assertEqual(len(v.lineas), cantidad)
                    with self.assertRaises(SunatApiError):
                        lab.ejecutar_operacion_sire(*ctx, op["id"], "", "", None)
                    with self.assertRaises(SunatApiError):
                        lab.seguimiento_operacion_sire(*ctx, op["id"])
            self.assertEqual(len(lab.listar_operaciones_sire(EMPRESA_ID, libro, PERIODO)), 3)
        self.http.assert_not_called()

    def test_observado_corrige_perfil_y_se_revalida(self):
        lab = self.lab("rce", "observado")
        ctx, op = self.preparar(lab, "COMPLEMENTAR")
        self.assertEqual(op["estado"], "ARCHIVO_OBSERVADO")
        self.assertIn("período tributario", op["errores_archivo"][0])
        with self.assertRaises(SunatApiError):
            lab.descargar_archivo_sire(*ctx, op["id"])
        local = next(f["local"][0] for f in op["comparacion"]["filas"] if f["estado"] == "SOLO_LOCAL")
        lab.asignar_periodo_comprobante(EMPRESA_ID, local["id"], PERIODO)
        lab.guardar_datos_sire(EMPRESA_ID, local["id"],
                               {"forma_emision":"FISICO", "confirmado":True, "destino_rce":"DG", "clasificacion_rce":"1"})
        ctx, listo = self.preparar(lab, "COMPLEMENTAR")
        self.assertEqual(listo["estado"], "LISTO")
        lab.guardar_datos_sire(EMPRESA_ID, local["id"], None)
        with self.assertRaises(SunatApiError):
            lab.descargar_archivo_sire(*ctx, listo["id"])
        self.http.assert_not_called()

    def test_no_candidatos_y_contexto_aislado(self):
        lab = self.lab("rvie", "sin_locales")
        ctx, op = self.preparar(lab, "COMPLEMENTAR")
        self.assertEqual(op["estado"], "ARCHIVO_OBSERVADO")
        self.assertIn("No hay comprobantes locales", op["errores_archivo"][0])
        with self.assertRaises(SunatApiError):
            lab.consultar_propuesta_sire(*ctx, "123456789012")
        with self.assertRaises(SunatApiError):
            lab.preparar_operacion_sire(2, "rvie", PERIODO, "ACEPTAR")
        lab.close()
        with self.assertRaises(SunatApiError):
            lab.listar_operaciones_sire(*ctx)
        self.http.assert_not_called()

    def test_interfaz_preparacion_vista_previa_y_descarga_cuatro_casos(self):
        app = QApplication.instance() or QApplication([])
        def esperar(view):
            for _ in range(200):
                app.processEvents()
                if not view._busy:
                    return
                QTest.qWait(10)
            self.fail("La operación de laboratorio no terminó")
        for libro in ("rvie", "rce"):
            lab = self.lab(libro)
            view = SirePropuestaDialog(lab, EMPRESA_ID, libro, PERIODO, "No Presentado", simulado=True)
            try:
                view.show()
                self.assertFalse(view.file_button.isEnabled())
                self.assertFalse(view.preview_button.isEnabled())
                view.request_button.click()
                esperar(view)
                for _ in range(2):
                    view.check_button.click()
                    esperar(view)
                self.assertEqual(view.table.rowCount(), 3)
                for accion in ("COMPLEMENTAR", "REEMPLAZAR"):
                    view.decision.setCurrentIndex(view.decision.findData(accion))
                    with patch("desktop.app.views.sire_propuesta_view.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes), \
                         patch("desktop.app.views.sire_propuesta_view.QInputDialog.getInt", return_value=(1, True)):
                        view.prepare_button.click()
                        esperar(view)
                    for _ in range(2):
                        view.review_button.click()
                        esperar(view)
                    self.assertTrue(view.preview_button.isEnabled(), view.message.text())
                    self.assertTrue(view.zip_button.isEnabled())
                    self.assertFalse(view.send_button.isEnabled())
                    a = view._op["archivo"]
                    result = lab.descargar_archivo_sire(EMPRESA_ID, libro, PERIODO, view._op["id"])
                    archivo = inspeccionar_archivo(result, a)
                    txt = Path(self.tmp.name)/archivo.nombre_txt
                    path = Path(self.tmp.name)/archivo.nombre_zip
                    def preview_exec(dialog):
                        self.assertEqual(dialog.table.rowCount(), a["campos"])
                        self.assertEqual(dialog.linea.toPlainText(), archivo.lineas[0])
                        return 2  # Guardar TXT desde la vista previa
                    with patch("desktop.app.views.sire_archivo_preview.SireArchivoPreview.exec", new=preview_exec), \
                         patch("desktop.app.views.sire_propuesta_view.QFileDialog.getSaveFileName", return_value=(str(txt), "")):
                        view.preview_button.click()
                        esperar(view)
                    self.assertEqual(txt.read_bytes(), archivo.txt_bytes)
                    self.assertIsNone(view._zip_descargado)
                    with patch("desktop.app.views.sire_propuesta_view.QFileDialog.getSaveFileName", return_value=(str(path), "")):
                        view.zip_button.click()
                        esperar(view)
                    self.assertEqual(path.read_bytes(), archivo.zip_bytes)
                    self.assertFalse(view.send_button.isEnabled())
                    # Cambiar de decisión no conserva acceso a un archivo de otra acción.
                    view.decision.setCurrentIndex(view.decision.findData("ACEPTAR"))
                    self.assertFalse(view.preview_button.isEnabled())
                    self.assertFalse(view.zip_button.isEnabled())
            finally:
                QThreadPool.globalInstance().waitForDone()
                view.close()
                view.deleteLater()
                app.processEvents()
        self.http.assert_not_called()
