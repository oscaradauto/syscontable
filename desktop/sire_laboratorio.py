"""Ejecutar desde el repositorio: python -m desktop.sire_laboratorio."""
import sys

from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout,
)

from desktop.app.services.sire_laboratorio import EMPRESA_ID, PERIODO, RUC, SireLaboratorio
from desktop.app.views.sire_propuesta_view import SirePropuestaDialog


class LaboratorioWindow(QDialog):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Syscontable · Laboratorio SIRE (sin conexión)")
        self.resize(660, 390)
        self.setStyleSheet("""
            QDialog, QWidget { background: #10171e; color: #edf2f7; }
            QLabel { font-size: 11pt; }
            QPushButton, QComboBox, QSpinBox { background: #233343; border: 1px solid #455b70;
                border-radius: 6px; padding: 7px 10px; }
            QPushButton:disabled { color: #788898; background: #18222d; }
            QPushButton:hover:enabled { background: #34516b; }
            QTableWidget, QPlainTextEdit, QLineEdit { background: #17232f; color: #edf2f7;
                alternate-background-color: #202d3b;
                selection-background-color: #2475b9; gridline-color: #34495d; }
            QHeaderView::section { background: #243444; color: #edf2f7; padding: 6px; }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(13)
        title = QLabel("Laboratorio SIRE")
        title.setStyleSheet("font-size: 22pt; font-weight: bold;")
        layout.addWidget(title)
        aviso = QLabel("DATOS FICTICIOS · SIN SUNAT · SIN MYSQL")
        aviso.setStyleSheet("background: #694617; color: #fff0ce; padding: 10px; font-weight: bold;")
        aviso.setWordWrap(True)
        layout.addWidget(aviso)
        texto = QLabel(f"Empresa sintética {RUC} · Período {PERIODO}. Cada apertura usa una "
                       "base SQLite nueva en memoria. Los archivos guardados quedan en una carpeta de pruebas.")
        texto.setWordWrap(True)
        layout.addWidget(texto)
        layout.addWidget(QLabel("Libro:"))
        self.libro = QComboBox()
        self.libro.addItem("RVIE · Ventas", "rvie")
        self.libro.addItem("RCE · Compras", "rce")
        layout.addWidget(self.libro)
        layout.addWidget(QLabel("Escenario:"))
        self.escenario = QComboBox()
        self.escenario.addItem("Válido: coincidencia, solo SUNAT y solo local", "valido")
        self.escenario.addItem("Observado: candidato sin período ni perfil SIRE", "observado")
        self.escenario.addItem("Sin candidatos locales", "sin_locales")
        layout.addWidget(self.escenario)
        row = QHBoxLayout()
        abrir = QPushButton("Abrir revisión simulada")
        abrir.setStyleSheet("background: #2367a2; font-weight: bold;")
        abrir.clicked.connect(self._abrir)
        row.addWidget(abrir, 1)
        salir = QPushButton("Salir")
        salir.clicked.connect(self.reject)
        row.addWidget(salir)
        layout.addLayout(row)

    def _abrir(self):
        try:
            api = SireLaboratorio(self.libro.currentData(), self.escenario.currentData())
        except (OSError, ValueError, RuntimeError):
            QMessageBox.warning(self, "Laboratorio", "No se pudo crear el escenario aislado.")
            return
        try:
            dialog = SirePropuestaDialog(api, EMPRESA_ID, api.libro, PERIODO, "No Presentado (simulado)",
                                         self, simulado=True)
            dialog.exec()
        finally:
            QThreadPool.globalInstance().waitForDone()
            api.close()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("SyscontableLaboratorioSIRE")
    dialog = LaboratorioWindow()
    dialog.exec()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
