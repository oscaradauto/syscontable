"""Pruebas del desglose SIRE por ejercicio y del flujo del escritorio."""
import os
import threading
import unittest
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QThreadPool
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from desktop.app.services.sire_periodos import (
    PRESENTADO, NO_PRESENTADO, OTRO, normalizar_periodos_sire,
)
from desktop.app.services.sunat_api_client import SunatApiError
from desktop.app.views.sunat_workspace_view import SunatWorkspaceView


RVIE = [
    {
        "numEjercicio": "2025", "desEstado": "Presentado",
        "lisPeriodos": [
            {"perTributario": "202501", "codEstado": "01", "desEstado": "Presentado"},
            {"perTributario": "202512", "codEstado": "01", "desEstado": "Presentado"},
        ],
    },
    {
        "numEjercicio": "2026", "desEstado": "Presentado",
        "lisPeriodos": [
            {"perTributario": "202611", "codEstado": "01", "desEstado": "Presentado"},
            {"perTributario": "202612", "codEstado": "03", "desEstado": "No Presentado"},
            {"perTributario": "202610", "codEstado": "08", "desEstado": "No obligado"},
        ],
    },
    {"numEjercicio": "2023", "desEstado": "No Presentado", "lisPeriodos": []},
]
RCE = {
    "numEjercicio": 2024, "desEstado": "Pendiente",
    "lisPeriodos": [
        {"perTributario": 202408, "codEstado": "03", "desEstado": "No Presentado"},
    ],
}


class SireNormalizationTests(unittest.TestCase):
    def test_nested_exercises_keep_annual_status_and_month_counts(self):
        resultado = normalizar_periodos_sire(RVIE)
        self.assertEqual([e.anio for e in resultado.ejercicios], ["2026", "2025", "2023"])
        anual = resultado.ejercicios[0]
        self.assertEqual(anual.estado, "Presentado")
        self.assertEqual([p.codigo for p in anual.periodos], ["202612", "202611", "202610"])
        self.assertEqual(anual.periodos[0].mes, "Diciembre")
        self.assertEqual(anual.cantidad(PRESENTADO), 1)
        self.assertEqual(anual.cantidad(NO_PRESENTADO), 1)
        self.assertEqual(anual.cantidad(OTRO), 1)
        self.assertEqual(resultado.ejercicios[-1].periodos, ())
        self.assertEqual(resultado.omitidos, 0)

    def test_single_exercise_and_wrapped_list(self):
        result = normalizar_periodos_sire(RCE)
        self.assertEqual(result.ejercicios[0].periodos[0].codigo, "202408")
        self.assertEqual(result.ejercicios[0].periodos[0].mes, "Agosto")
        wrapped = normalizar_periodos_sire({"lisEjercicios": RVIE})
        self.assertEqual(wrapped.ejercicios, normalizar_periodos_sire(RVIE).ejercicios)

    def test_flat_response_aliases_missing_status_and_months(self):
        result = normalizar_periodos_sire({"periodos": [
            {"periodo": "2026-02", "codigoEstado": "01", "descripcionEstado": "presentado"},
            {"periodoTributario": "202512", "codEstado": "99"},
            {"perTributario": "202613", "desEstado": "Presentado"},
            {"perTributario": "202601", "desEstado": "otro"},
        ]})
        self.assertEqual([e.anio for e in result.ejercicios], ["2026", "2025"])
        self.assertEqual(result.omitidos, 1)
        self.assertEqual(len(result.ejercicios[0].periodos), 2)
        self.assertEqual(result.ejercicios[0].estado, "")
        self.assertEqual(result.ejercicios[1].periodos[0].estado, "Sin descripción")
        self.assertEqual(result.ejercicios[1].periodos[0].codigo_estado, "99")

    def test_repeated_conflicting_and_wrong_year(self):
        result = normalizar_periodos_sire([{
            "numEjercicio": 2026,
            "lisPeriodos": [
                {"perTributario": "202612", "codEstado": "01", "desEstado": "Presentado"},
                {"perTributario": "202612", "codEstado": "01", "desEstado": "Presentado"},
                {"perTributario": "202612", "codEstado": "03", "desEstado": "No Presentado"},
                {"perTributario": "202512", "codEstado": "01", "desEstado": "Presentado"},
                "inválido",
            ],
        }])
        ejercicio = result.ejercicios[0]
        self.assertEqual(len(ejercicio.periodos), 1)
        self.assertEqual(ejercicio.periodos[0].estado, "Estados contradictorios")
        self.assertEqual(ejercicio.cantidad(OTRO), 1)
        self.assertEqual(result.repetidos, 2)
        self.assertEqual(result.conflictos, 1)
        self.assertEqual(result.omitidos, 2)

    def test_empty_and_unrecognized_response(self):
        self.assertEqual(normalizar_periodos_sire([]).ejercicios, ())
        self.assertEqual(normalizar_periodos_sire({"lisPeriodos": []}).ejercicios, ())
        with self.assertRaises(ValueError):
            normalizar_periodos_sire({"message": "Respuesta inesperada"})


class SirePeriodsViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.api = Mock()
        self.api.consultar_periodos_sire.return_value = RVIE
        self.workspace = SunatWorkspaceView(7, "EMPRESA DEMOSTRACIÓN", api_client=self.api)
        self.workspace._show_page(1)
        self.view = self.workspace.sire_view
        self.workspace.resize(1280, 800)
        self.workspace.show()
        self.app.processEvents()

    def tearDown(self):
        QThreadPool.globalInstance().waitForDone(5000)
        self.app.processEvents()
        self.workspace.close()
        self.workspace.deleteLater()
        self.app.processEvents()

    def wait_result(self):
        for _ in range(180):
            self.app.processEvents()
            if not self.view.is_busy:
                return
            QTest.qWait(20)
        self.fail("La consulta asíncrona no terminó")

    def consult(self):
        self.view.sire_button.click()
        self.wait_result()

    def test_click_year_changes_detail_without_new_request(self):
        self.consult()
        self.api.consultar_periodos_sire.assert_called_once_with(7, "rvie")
        self.assertEqual(self.view.sire_table.rowCount(), 3)
        self.assertEqual(self.view.sire_table.item(0, 0).text(), "2026")
        self.assertEqual(self.view.sire_table.item(0, 4).text(), "1")
        self.assertEqual(self.view.month_table.rowCount(), 3)
        self.assertEqual(self.view.month_table.item(0, 0).text(), "202612")
        self.assertIn("2026", self.view.detail_title.text())
        self.view.filter_combo.setCurrentIndex(self.view.filter_combo.findData(NO_PRESENTADO))
        self.assertEqual(self.view.month_table.rowCount(), 1)
        self.assertEqual(self.view.month_table.item(0, 3).text(), "No Presentado")
        self.view.sire_table.selectRow(1)
        self.assertIn("2025", self.view.detail_title.text())
        self.assertEqual(self.view.filter_combo.currentIndex(), 0)
        self.assertEqual(self.view.month_table.rowCount(), 2)
        self.view.sire_table.selectRow(2)
        self.assertEqual(self.view.month_table.rowCount(), 0)
        self.assertIn("no informó períodos", self.view.detail_summary.text())
        self.assertEqual(self.api.consultar_periodos_sire.call_count, 1)

    def test_book_change_clears_results_and_rce_remains_separate(self):
        self.consult()
        self.view.book_combo.setCurrentIndex(1)
        self.assertEqual(self.view.sire_table.rowCount(), 0)
        self.assertEqual(self.view.month_table.rowCount(), 0)
        self.assertTrue(self.view.annual_panel.isHidden())
        self.api.consultar_periodos_sire.return_value = RCE
        self.consult()
        self.api.consultar_periodos_sire.assert_called_with(7, "rce")
        self.assertEqual(self.view.sire_table.item(0, 0).text(), "2024")
        self.assertEqual(self.view.month_table.item(0, 1).text(), "Agosto")

    def test_retry_preserves_selected_year_error_clears_results(self):
        self.consult()
        self.view.sire_table.selectRow(1)
        self.consult()
        self.assertIn("2025", self.view.detail_title.text())
        self.api.consultar_periodos_sire.side_effect = SunatApiError("Sesión vencida")
        self.consult()
        self.assertEqual(self.view.sire_table.rowCount(), 0)
        self.assertTrue(self.view.detail_panel.isHidden())
        self.assertIn("Sesión vencida", self.view.sire_message.text())
        self.assertTrue(self.view.book_combo.isEnabled())

    def test_while_request_running_navigation_and_logout_are_locked(self):
        release = threading.Event()
        def respond(*_args):
            release.wait(3)
            return RVIE
        self.api.consultar_periodos_sire.side_effect = respond
        try:
            self.view.sire_button.click()
            self.assertTrue(self.view.is_busy)
            self.assertFalse(self.view.book_combo.isEnabled())
            self.assertFalse(self.workspace.logout_button.isEnabled())
            self.assertTrue(all(not button.isEnabled() for button in self.workspace.nav_buttons))
        finally:
            release.set()
            self.wait_result()
        self.assertTrue(self.workspace.logout_button.isEnabled())
        self.assertTrue(all(button.isEnabled() for button in self.workspace.nav_buttons))


if __name__ == "__main__":
    unittest.main()
