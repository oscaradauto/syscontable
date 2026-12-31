"""Pruebas del tema compartido: contraste visual y controles nativos."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFrame, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from desktop.app.ui.theme import apply_theme, PRIMARY, DISABLED_BG, sidebar_menu_icon


def _has_color(pixmap, color, minimum=8):
    """Comprueba el color de relleno, no la geometría de una fuente o plataforma."""
    image = pixmap.toImage()
    expected = QColor(color).rgb()
    matches = 0
    for y in range(image.height()):
        for x in range(image.width()):
            if image.pixelColor(x, y).rgb() == expected:
                matches += 1
                if matches >= minimum:
                    return True
    return False


class ThemeDesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.previous = (cls.app.style().objectName(), cls.app.palette(),
                        cls.app.font(), cls.app.styleSheet())
        apply_theme(cls.app)

    @classmethod
    def tearDownClass(cls):
        name, palette, font, stylesheet = cls.previous
        cls.app.setStyleSheet("")
        if name:
            cls.app.setStyle(name)
        cls.app.setPalette(palette)
        cls.app.setFont(font)
        cls.app.setStyleSheet(stylesheet)

    def setUp(self):
        self.dialog = QDialog()
        self.layout = QVBoxLayout(self.dialog)

    def tearDown(self):
        self.dialog.close()
        self.dialog.deleteLater()
        self.app.processEvents()

    def _show(self, *widgets):
        for widget in widgets:
            self.layout.addWidget(widget)
        self.dialog.resize(420, 250)
        self.dialog.show()
        self.app.processEvents()

    def test_checkbox_has_visible_outline_checked_mark_and_disabled_variant(self):
        check = QCheckBox("Confirmar revisión")
        self._show(check)
        self.assertTrue(_has_color(check.grab(), "#a5bbd0"))
        check.setFocus()
        QTest.keyClick(check, Qt.Key.Key_Space)
        self.app.processEvents()
        self.assertTrue(check.isChecked())
        self.assertTrue(_has_color(check.grab(), "#76bdff"))
        # Marca oscura sobre el fondo claro, además del cambio de color.
        self.assertTrue(_has_color(check.grab(), "#102c47"))
        check.setEnabled(False)
        self.app.processEvents()
        self.assertTrue(_has_color(check.grab(), "#29323b"))
        QTest.keyClick(check, Qt.Key.Key_Space)
        self.assertTrue(check.isChecked())

    def test_table_uses_same_visible_checkboxes_and_respects_item_flags(self):
        table = QTableWidget(3, 1)
        table.verticalHeader().hide()
        table.setColumnWidth(0, 150)
        for row in range(3):
            item = QTableWidgetItem()
            item.setFlags(
                Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable
                if row < 2 else Qt.ItemFlag.NoItemFlags
            )
            item.setCheckState(Qt.CheckState.Checked if row == 1 else Qt.CheckState.Unchecked)
            table.setItem(row, 0, item)
        self._show(table)
        for row, color in enumerate(("#a5bbd0", "#76bdff", "#29323b")):
            cell = table.viewport().grab(table.visualItemRect(table.item(row, 0)))
            self.assertTrue(_has_color(cell, color), f"Indicador no visible en fila {row}")
        self.assertFalse(table.item(2, 0).flags() & Qt.ItemFlag.ItemIsUserCheckable)

    def test_primary_button_disabled_is_not_visually_active(self):
        button = QPushButton("Confirmar y registrar")
        button.setObjectName("primary")
        self._show(button)
        self.assertTrue(_has_color(button.grab(), PRIMARY))
        fired = []
        button.clicked.connect(lambda: fired.append(True))
        button.setEnabled(False)
        self.app.processEvents()
        self.assertTrue(_has_color(button.grab(), DISABLED_BG))
        self.assertFalse(_has_color(button.grab(), PRIMARY))
        button.click()
        self.assertEqual(fired, [])
        button.setEnabled(True)
        button.click()
        self.assertEqual(fired, [True])

    def test_combobox_arrow_and_native_selection(self):
        combo = QComboBox()
        combo.addItems(["Ventas", "Compras"])
        self._show(combo)
        # El desplegable conserva su botón lateral y navegación por teclado.
        self.assertTrue(_has_color(combo.grab(), "#2c4154"))
        combo.setFocus()
        QTest.keyClick(combo, Qt.Key.Key_Down)
        self.assertEqual(combo.currentText(), "Compras")

    def test_barra_superior_menu_seleccionado_y_accion_comparten_azul(self):
        topbar = QFrame()
        topbar.setObjectName("topbar")
        layout = QVBoxLayout(topbar)
        company = QLabel("Empresa de prueba")
        company.setObjectName("companyName")
        status = QLabel("● SIRE AUTENTICADO")
        status.setObjectName("connected")
        layout.addWidget(company)
        layout.addWidget(status)
        toggle = QPushButton()
        toggle.setObjectName("sidebarToggle")
        toggle.setIcon(sidebar_menu_icon())
        self.assertFalse(toggle.icon().isNull())
        layout.addWidget(toggle)
        selected = QPushButton("Consulta de CPE")
        selected.setObjectName("navActive")
        other = QPushButton("Comprobantes")
        primary = QPushButton("Consultar validez")
        primary.setObjectName("primary")
        self._show(topbar, selected, other, primary)
        self.assertTrue(_has_color(topbar.grab(), PRIMARY))
        self.assertTrue(_has_color(selected.grab(), PRIMARY))
        self.assertTrue(_has_color(primary.grab(), PRIMARY))
        self.assertTrue(_has_color(toggle.grab(), PRIMARY))
        self.assertFalse(_has_color(other.grab(), PRIMARY))
        selected.setEnabled(False)
        self.app.processEvents()
        self.assertTrue(_has_color(selected.grab(), PRIMARY))
        self.assertFalse(selected.isEnabled())
