"""Administración del plan contable de la empresa activa (solo MySQL)."""
import csv
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)
from desktop.app.services.plan_contable import COLUMNAS, cuentas_iniciales, leer_plan_csv, cuentas_diario_faltantes
from desktop.app.services.sunat_api_client import SunatApiError


class CuentaForm(QDialog):
    def __init__(self, parent, cuenta=None):
        super().__init__(parent)
        self.setWindowTitle("Editar cuenta" if cuenta else "Nueva cuenta")
        self.resize(530, 240)
        layout = QFormLayout(self)
        self.codigo = QLineEdit((cuenta or {}).get("codigo", ""))
        self.codigo.setMaxLength(12)
        self.codigo.setReadOnly(cuenta is not None)
        self.nombre = QLineEdit((cuenta or {}).get("nombre", ""))
        self.nombre.setMaxLength(200)
        self.imputable = QCheckBox("Permitir asignación a comprobantes")
        self.imputable.setChecked((cuenta or {}).get("imputable", True))
        self.activa = QCheckBox("Cuenta activa")
        self.activa.setChecked((cuenta or {}).get("activa", True))
        layout.addRow("Código:", self.codigo)
        layout.addRow("Nombre:", self.nombre)
        layout.addRow(self.imputable)
        layout.addRow(self.activa)
        nota = QLabel("Para una subcuenta debe existir su cuenta superior de agrupación.")
        nota.setWordWrap(True)
        layout.addRow(nota)
        actions = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        actions.button(QDialogButtonBox.StandardButton.Save).setText("Guardar")
        actions.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        actions.accepted.connect(self.accept)
        actions.rejected.connect(self.reject)
        layout.addRow(actions)

    def datos(self):
        return {"codigo": self.codigo.text().strip(), "nombre": self.nombre.text().strip(),
                "imputable": self.imputable.isChecked(), "activa": self.activa.isChecked()}


class PlanContableView(QWidget):
    def __init__(self, empresa_id, api, parent=None):
        super().__init__(parent)
        self.empresa_id, self.api = empresa_id, api
        self.cuentas = []
        self.cargado = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 18)
        title = QLabel("Plan contable")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        self.info = QLabel("Administra las cuentas de la empresa activa. Los códigos se conservan como texto.")
        self.info.setWordWrap(True)
        self.info.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.info)
        bar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar por código o nombre")
        self.search.textChanged.connect(self._render)
        bar.addWidget(self.search, 1)
        self.reload = QPushButton("Actualizar")
        self.reload.clicked.connect(self.cargar)
        bar.addWidget(self.reload)
        layout.addLayout(bar)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Código", "Nombre de cuenta", "Tipo", "Estado"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 130)
        self.table.setColumnWidth(2, 160)
        self.table.setColumnWidth(3, 110)
        self.table.itemSelectionChanged.connect(self._sync)
        self.table.itemDoubleClicked.connect(lambda *_: self._editar())
        layout.addWidget(self.table, 1)
        actions = QHBoxLayout()
        self.nueva = QPushButton("Nueva cuenta")
        self.nueva.clicked.connect(self._nueva)
        self.editar = QPushButton("Editar cuenta")
        self.editar.clicked.connect(self._editar)
        self.inicial = QPushButton("Cargar cuentas iniciales")
        self.inicial.clicked.connect(self._inicial)
        self.diario = QPushButton("Completar cuentas del diario")
        self.diario.clicked.connect(self._completar_diario)
        self.importar = QPushButton("Importar plan CSV")
        self.importar.clicked.connect(self._importar)
        plantilla = QPushButton("Plantilla CSV")
        plantilla.clicked.connect(self._plantilla)
        for btn in (self.nueva, self.editar, self.inicial, self.diario, self.importar, plantilla):
            actions.addWidget(btn)
        actions.addStretch()
        layout.addLayout(actions)
        self._sync()

    def showEvent(self, event):
        super().showEvent(event)
        self.cargar()

    def _sync(self):
        self.nueva.setEnabled(self.cargado)
        self.editar.setEnabled(self.cargado and self.table.currentRow() >= 0 and bool(self.table.selectedItems()))
        self.importar.setEnabled(self.cargado)
        self.inicial.setVisible(self.cargado and not self.cuentas)
        self.diario.setVisible(self.cargado and bool(self.cuentas) and bool(cuentas_diario_faltantes(self.cuentas)))

    def _render(self, *_):
        consulta = self.search.text().strip().casefold()
        self.table.setRowCount(0)
        for cuenta in self.cuentas:
            if consulta not in (cuenta["codigo"] + " " + cuenta["nombre"]).casefold():
                continue
            i = self.table.rowCount()
            self.table.insertRow(i)
            for j, v in enumerate((cuenta["codigo"], cuenta["nombre"],
                                   "Imputable" if cuenta["imputable"] else "Agrupación",
                                   "Activa" if cuenta["activa"] else "Inactiva")):
                self.table.setItem(i, j, QTableWidgetItem(v))
        self._sync()

    def _aplicar(self, cuentas):
        if not isinstance(cuentas, list):
            raise ValueError("La API local no devolvió el plan contable.")
        self.cuentas = cuentas
        self.cargado = True
        self.info.setText(f"{len(cuentas)} cuentas · {sum(c['activa'] and c['imputable'] for c in cuentas)} disponibles para asignar.")
        self._render()

    def cargar(self):
        try:
            self._aplicar(self.api.listar_cuentas(self.empresa_id))
        except (SunatApiError, ValueError) as exc:
            self.cargado = False
            self.cuentas = []
            self.info.setText("No se pudo consultar el plan: " + str(exc))
            self._render()

    def _guardar(self, datos, editar=False):
        try:
            result = (self.api.editar_cuenta(self.empresa_id, datos[0]) if editar
                      else self.api.agregar_cuentas(self.empresa_id, datos))
            self._aplicar(result)
            return True
        except (SunatApiError, ValueError) as exc:
            QMessageBox.warning(self, "Plan contable", str(exc))
            return False

    def _nueva(self):
        if self.cargado:
            dialog = CuentaForm(self)
            while dialog.exec() == QDialog.DialogCode.Accepted:
                if self._guardar([dialog.datos()]):
                    break

    def _editar(self):
        row = self.table.currentRow()
        if not self.cargado or row < 0 or not self.table.selectedItems():
            return
        codigo = self.table.item(row, 0).text()
        cuenta = next(c for c in self.cuentas if c["codigo"] == codigo)
        dialog = CuentaForm(self, cuenta)
        while dialog.exec() == QDialog.DialogCode.Accepted:
            if self._guardar([dialog.datos()], editar=True):
                break

    def _inicial(self):
        if self.cargado and not self.cuentas and QMessageBox.question(
                self, "Cuentas iniciales",
                "Cargar una selección de cuentas de compras, servicios y ventas basada en PCGE 2019. "
                "No es el catálogo completo; el contador puede ampliarlo. ¿Continuar?") == QMessageBox.StandardButton.Yes:
            self._guardar(cuentas_iniciales())

    def _completar_diario(self):
        cuentas = cuentas_diario_faltantes(self.cuentas)
        if self.cargado and cuentas and QMessageBox.question(
                self, "Completar cuentas",
                f"Agregar {len(cuentas)} cuentas comerciales, de efectivo e IGV faltantes. No se reemplazará ninguna cuenta existente. ¿Continuar?"
        ) == QMessageBox.StandardButton.Yes:
            self._guardar(cuentas)

    def _plantilla(self):
        path, _ = QFileDialog.getSaveFileName(self, "Guardar plantilla", "plan_contable.csv", "CSV (*.csv)")
        if path:
            try:
                with Path(path).open("w", encoding="utf-8-sig", newline="") as f:
                    writer = csv.DictWriter(f, fieldnames=COLUMNAS)
                    writer.writeheader()
                    writer.writerows(dict(c, imputable=int(c["imputable"]), activa=int(c["activa"])) for c in cuentas_iniciales())
            except OSError as exc:
                QMessageBox.warning(self, "Plantilla", str(exc))

    def _importar(self):
        if not self.cargado:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Abrir plan de cuentas", "", "CSV (*.csv)")
        if not path:
            return
        try:
            with Path(path).open("rb") as f:
                cuentas = leer_plan_csv(f.read(2 * 1024 * 1024 + 1))
        except (OSError, ValueError, UnicodeError, csv.Error) as exc:
            QMessageBox.warning(self, "Importar plan", str(exc))
            return
        if QMessageBox.question(
                self, "Importar plan", f"Agregar {len(cuentas)} cuentas al plan de la empresa. "
                "Se rechazará todo el lote si contiene códigos existentes o una jerarquía inválida. ¿Continuar?") == QMessageBox.StandardButton.Yes:
            self._guardar(cuentas)


def abrir_plan_contable(parent, empresa_id, api):
    dialog = QDialog(parent)
    dialog.setWindowTitle("Plan contable · Empresa activa")
    dialog.resize(970, 610)
    layout = QVBoxLayout(dialog)
    layout.addWidget(PlanContableView(empresa_id, api), 1)
    close = QPushButton("Cerrar")
    close.clicked.connect(dialog.accept)
    layout.addWidget(close)
    dialog.exec()
