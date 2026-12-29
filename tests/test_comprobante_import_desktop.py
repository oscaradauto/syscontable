import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt, QThreadPool
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from desktop.app.services.sunat_api_client import SunatApiClient, SunatApiError
from desktop.app.views.comprobante_import_view import ComprobanteImportView


def vista():
    rows = []
    for number, estado, operacion in (
        (2, "VALIDO", "VENTA"),
        (3, "VALIDO", "COMPRA"),
        (4, "DUPLICADO_BD", "VENTA"),
        (5, "DUPLICADO_ARCHIVO", "COMPRA"),
        (6, "ERROR", "VENTA"),
    ):
        rows.append({
            "fila": number, "estado": estado,
            "datos": None if estado == "ERROR" else {
                "tipo_operacion": operacion, "serie": "F001", "numero": str(number),
                "importe_total": "118.00",
            },
            "errores": [] if estado == "VALIDO" else ["Revisar fila"],
        })
    return {
        "filas": rows, "validos": 2, "total_filas": 5, "errores": 1,
        "seleccion_filas_disponible": True,
        "duplicados_bd": 1, "duplicados_archivo": 1,
    }


class ImportClientTests(unittest.TestCase):
    def test_envia_multipart_y_autorizacion_explicita(self):
        api = SunatApiClient()
        with patch.object(api, "_request", return_value={}) as request:
            api.previsualizar_importacion(7, "lote.xlsx", b"archivo")
            args, kwargs = request.call_args
            self.assertEqual(args, ("POST", "/api/v1/empresas/7/comprobantes/importacion/previsualizar"))
            self.assertEqual(kwargs["files"]["archivo"], (
                "lote.xlsx", b"archivo", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ))
            self.assertNotIn("data", kwargs)
            api.confirmar_importacion(7, "lote.csv", b"original", [2, 3])
            args, kwargs = request.call_args
            self.assertEqual(args[1], "/api/v1/empresas/7/comprobantes/importacion/confirmar")
            self.assertEqual(json.loads(kwargs["data"]["filas_autorizadas"]), [2, 3])
            self.assertEqual(kwargs["files"]["archivo"], ("lote.csv", b"original", "text/csv"))
            with self.assertRaises(SunatApiError):
                api.confirmar_importacion(7, "lote.csv", b"original", [])
            self.assertEqual(request.call_count, 2)


class ImportViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.api = Mock()
        self.api.listar_empresas.return_value = [
            {"id": 7, "ruc": "20123456789", "razon_social": "EMPRESA PRUEBA", "activo": True},
            {"id": 8, "ruc": "20111111111", "razon_social": "SEGUNDA EMPRESA", "activo": True},
            {"id": 9, "ruc": "20999999999", "razon_social": "INACTIVA", "activo": False},
        ]
        self.api.previsualizar_importacion.return_value = vista()
        self.view = ComprobanteImportView(api_client=self.api)
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "lote.csv"
        self.path.write_bytes(b"archivo original")
        self.view.refresh_companies()
        self._wait()
        self.view.company_combo.setCurrentIndex(self.view.company_combo.findData(7))
        self.view._load_file(str(self.path))

    def tearDown(self):
        QThreadPool.globalInstance().waitForDone(5000)
        self.app.processEvents()
        self.view.close()
        self.view.deleteLater()
        self.app.processEvents()
        self.directory.cleanup()

    def _wait(self):
        for _ in range(100):
            self.app.processEvents()
            if not self.view._busy:
                return
            QTest.qWait(25)
        self.fail("La operación asíncrona no terminó.")

    def _preview(self):
        self.assertTrue(self.view.preview_button.isEnabled())
        self.view._preview()
        self._wait()
        self.assertEqual(self.view._seleccion, {2, 3})

    def test_revision_obligatoria_y_solo_validos_seleccionables(self):
        self.assertFalse(self.view.confirm_button.isEnabled())
        self.assertEqual(self.view.company_combo.findData(9), -1)
        self._preview()
        self.assertEqual(self.view.table.rowCount(), 5)
        self.api.confirmar_importacion.assert_not_called()
        for row in range(2, 5):
            self.assertFalse(self.view.table.item(row, 0).flags() & Qt.ItemFlag.ItemIsUserCheckable)
        self.view.table.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
        self.assertEqual(self.view._seleccion, {3})
        self.view.filter_combo.setCurrentIndex(self.view.filter_combo.findData("ERROR"))
        self.assertEqual(self.view.table.rowCount(), 1)
        self.assertEqual(self.view._seleccion, {3})
        self.view.operation_combo.setCurrentIndex(self.view.operation_combo.findData("VENTA"))
        self.assertFalse(self.view.confirm_button.isEnabled())
        self.view._select_all()
        self.assertEqual(self.view._seleccion, {2})

    def test_confirmacion_explicita_y_mismos_bytes_revisados(self):
        self._preview()
        self.view.table.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
        with patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.No):
            self.view._confirm()
        self.api.confirmar_importacion.assert_not_called()
        self.path.write_bytes(b"archivo cambiado en disco")
        result = vista()
        result.update(importados=1, filas_importadas=[3])
        self.api.confirmar_importacion.return_value = result
        with patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.Yes):
            self.view._confirm()
            self._wait()
        self.api.confirmar_importacion.assert_called_once_with(7, "lote.csv", b"archivo original", [3])
        self.assertFalse(self.view.confirm_button.isEnabled())
        self.assertIn("1 comprobante(s) guardado(s)", self.view.status.text())
        self.assertEqual(self.view.table.item(1, 2).text(), "Importado")
        self.assertEqual(self.view.table.item(0, 2).text(), "No importado")

    def test_cambio_empresa_invalida_revision_y_error_no_reintenta(self):
        self._preview()
        self.view.company_combo.setCurrentIndex(self.view.company_combo.findData(8))
        self.assertFalse(self.view.confirm_button.isEnabled())
        self.assertEqual(self.view.table.rowCount(), 0)
        self._preview()
        self.api.confirmar_importacion.side_effect = SunatApiError("Conflicto de duplicados")
        with patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.Yes):
            self.view._confirm()
            self._wait()
        self.assertFalse(self.view.confirm_button.isEnabled())
        self.assertIn("previsualiza de nuevo", self.view.status.text())
        self.api.confirmar_importacion.assert_called_once()

    def test_backend_anterior_no_permite_confirmar(self):
        result = vista()
        del result["seleccion_filas_disponible"]
        self.api.previsualizar_importacion.return_value = result
        self.view._preview()
        self._wait()
        self.assertFalse(self.view.confirm_button.isEnabled())
        self.assertIn("Actualiza y reinicia la API", self.view.status.text())

    def test_archivo_invalido_invalida_revision(self):
        self._preview()
        bad = self.path.with_suffix(".xls")
        bad.write_bytes(b"archivo")
        self.view._load_file(str(bad))
        self.assertFalse(self.view.confirm_button.isEnabled())
        self.assertFalse(self.view.preview_button.isEnabled())
        self.assertIn("Formato no permitido", self.view.status.text())


if __name__ == "__main__":
    unittest.main()
