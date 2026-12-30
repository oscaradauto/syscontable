"""Importación local de comprobantes para la empresa de la sesión SUNAT."""

import csv
from datetime import date
import re
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal, Slot
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
    QFrame, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QSizePolicy,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from desktop.app.services.sunat_api_client import SunatApiClient, SunatApiError
from desktop.app.services.sire_descarga import preparar_consulta_local
from desktop.app.views.sire_consulta_dialog import SireConsultaDialog


MAX_FILE_SIZE = 10 * 1024 * 1024
COLUMNAS_PLANTILLA = (
    "tipo_operacion", "tipo_comprobante", "serie", "numero",
    "tipo_documento_contraparte", "numero_documento_contraparte",
    "razon_social_contraparte", "fecha_emision", "fecha_vencimiento",
    "codigo_moneda", "tipo_cambio", "base_gravada", "base_exonerada",
    "base_inafecta", "igv", "isc", "otros_tributos", "otros_cargos",
    "importe_total", "tipo_comprobante_modificado", "serie_modificada",
    "numero_modificado", "fecha_emision_modificada", "periodo_tributario",
)
ESTADOS = {
    "VALIDO": ("Válido", "#38c995"),
    "ERROR": ("Error", "#ff8c8c"),
    "DUPLICADO_BD": ("Duplicado en BD", "#f0b966"),
    "DUPLICADO_ARCHIVO": ("Duplicado en archivo", "#f0b966"),
    "IMPORTADO": ("Importado", "#38c995"),
    "NO_IMPORTADO": ("No importado", "#94a3b3"),
}


class _TaskSignals(QObject):
    result = Signal(object)
    error = Signal(str)


class _ApiTask(QRunnable):
    """Realiza la petición fuera del hilo de la interfaz."""

    def __init__(self, action):
        super().__init__()
        self.action = action
        self.signals = _TaskSignals()

    def run(self):
        try:
            result = self.action()
        except SunatApiError as error:
            self.signals.error.emit(str(error))
        except Exception:
            self.signals.error.emit("No se pudo completar la operación con el backend.")
        else:
            self.signals.result.emit(result)


def filas_elegibles(resultado, operacion=None):
    """Solo se pueden autorizar filas válidas de la operación seleccionada."""
    return {
        fila["fila"] for fila in resultado.get("filas", [])
        if fila["estado"] == "VALIDO" and (
            operacion is None
            or (fila.get("datos") or {}).get("tipo_operacion") == operacion
        )
    }


class ComprobanteImportView(QWidget):
    """Selecciona, previsualiza y autoriza un lote antes de persistirlo."""

    busy_changed = Signal(bool)

    def __init__(self, empresa_id: int, empresa_label: str, parent=None, api_client=None):
        super().__init__(parent)
        self.api = api_client or SunatApiClient(timeout=90)
        self._empresa_id = empresa_id
        self._empresa_label = empresa_label
        self._filename = ""
        self._contenido = b""
        self._resultado = {}
        self._seleccion = set()
        self._confirmable = False
        self._busy = False
        self._task = None
        self._pending_kind = None
        self._build_ui()
        self._sync_controls()

    def _build_ui(self):
        self.setStyleSheet("""
            QWidget { background: #0f1216; color: #edf2f7; font-family: "Segoe UI"; font-size: 10pt; }
            QLabel#title { font-size: 20px; font-weight: 750; }
            QLabel#muted { color: #94a3b3; }
            QLabel#summary { color: #edf2f7; font-weight: 650; padding: 9px; background: #171e26; border: 1px solid #2b3744; border-radius: 8px; }
            QLineEdit, QComboBox { background: #1c2530; border: 1px solid #2b3744; border-radius: 8px; padding: 7px 9px; }
            QComboBox QAbstractItemView { background: #171e26; selection-background-color: #263d54; }
            QPushButton { background: #1c2530; border: 1px solid #2b3744; border-radius: 8px; padding: 8px 12px; }
            QPushButton:hover { background: #263544; }
            QPushButton#primary { background: #2378bd; color: white; font-weight: 750; }
            QPushButton:disabled, QPushButton#primary:disabled { background: #1b2026; color: #687584; }
            QTableWidget { background: #171e26; alternate-background-color: #1c2530; gridline-color: #2b3744; border: 1px solid #2b3744; selection-background-color: #263d54; selection-color: white; }
            QHeaderView::section { background: #202a35; color: #edf2f7; padding: 7px; border: 0; border-bottom: 1px solid #2b3744; font-weight: 650; }
        """)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        content = QWidget()
        scroll.setWidget(content)
        outer.addWidget(scroll)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 18, 24, 18)
        layout.setSpacing(10)
        head = QHBoxLayout()
        title = QLabel("Importar comprobantes")
        title.setObjectName("title")
        head.addWidget(title, 1)
        self.registrados_button = QPushButton("Ver comprobantes registrados")
        self.registrados_button.clicked.connect(self._ver_registrados)
        head.addWidget(self.registrados_button)
        layout.addLayout(head)
        description = QLabel(
            "Revisa tus compras y ventas antes de guardarlas en Syscontable. "
            "Esta operación no envía información a SUNAT."
        )
        description.setWordWrap(True)
        description.setObjectName("muted")
        layout.addWidget(description)

        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.company_label = QLabel(self._empresa_label)
        self.company_label.setTextFormat(Qt.TextFormat.PlainText)
        self.company_label.setWordWrap(True)
        form.addRow("Empresa conectada:", self.company_label)

        self.operation_combo = QComboBox()
        self.operation_combo.addItem("Ventas y compras (según el archivo)", None)
        self.operation_combo.addItem("Solo ventas", "VENTA")
        self.operation_combo.addItem("Solo compras", "COMPRA")
        self.operation_combo.currentIndexChanged.connect(self._operation_changed)
        form.addRow("Operación:", self.operation_combo)

        self.file_display = QLineEdit()
        self.file_display.setReadOnly(True)
        self.file_display.setPlaceholderText("Archivo CSV o Excel (.xlsx)")
        self.browse_button = QPushButton("Seleccionar archivo")
        self.browse_button.clicked.connect(self._choose_file)
        file_row = QHBoxLayout()
        file_row.addWidget(self.file_display, 1)
        file_row.addWidget(self.browse_button)
        form.addRow("Archivo:", file_row)
        layout.addLayout(form)

        file_actions = QHBoxLayout()
        self.template_button = QPushButton("Plantilla CSV")
        self.template_button.clicked.connect(self._save_template)
        file_actions.addWidget(self.template_button)
        self.preview_button = QPushButton("Previsualizar y validar")
        self.preview_button.setObjectName("primary")
        self.preview_button.clicked.connect(self._preview)
        file_actions.addWidget(self.preview_button)
        file_actions.addStretch()
        layout.addLayout(file_actions)
        self.summary = QLabel("Sin previsualización.")
        self.summary.setObjectName("summary")
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)

        filters = QHBoxLayout()
        self.filter_combo = QComboBox()
        self.filter_combo.addItem("Todos los estados", None)
        for code, (label, _color) in ESTADOS.items():
            self.filter_combo.addItem(label, code)
        self.filter_combo.currentIndexChanged.connect(self._render_table)
        filters.addWidget(self.filter_combo, 1)
        self.select_button = QPushButton("Seleccionar válidos")
        self.select_button.clicked.connect(self._select_all)
        self.clear_button = QPushButton("Desmarcar")
        self.clear_button.clicked.connect(self._clear_selection)
        filters.addWidget(self.select_button)
        filters.addWidget(self.clear_button)
        layout.addLayout(filters)

        self.table = QTableWidget(0, 13)
        self.table.setHorizontalHeaderLabels([
            "Importar", "Fila", "Estado", "Operación", "Serie / número", "Moneda",
            "Total", "Observaciones", "Tipo", "Emisión", "Documento", "Contraparte", "Período tributario",
        ])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.table.setMinimumHeight(100)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for index, width in enumerate((78, 52, 147, 85, 132, 65, 98, 290, 55, 98, 120, 185, 130)):
            self.table.setColumnWidth(index, width)
        self.table.itemChanged.connect(self._item_changed)
        self.table.cellDoubleClicked.connect(self._show_detail)
        layout.addWidget(self.table, 1)

        footer = QHBoxLayout()
        self.selection_label = QLabel("0 filas autorizadas")
        self.selection_label.setWordWrap(True)
        footer.addWidget(self.selection_label, 1)
        self.confirm_button = QPushButton("Confirmar importación")
        self.confirm_button.setObjectName("primary")
        self.confirm_button.clicked.connect(self._confirm)
        footer.addWidget(self.confirm_button)
        layout.addLayout(footer)
        self.status = QLabel("Selecciona un archivo para esta empresa. Máximo 10 MB / 5.000 filas.")
        self.status.setObjectName("muted")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)

    @property
    def is_busy(self):
        return self._busy

    def _ver_registrados(self):
        if self._busy:
            return
        selector = QDialog(self)
        selector.setWindowTitle("Comprobantes registrados · MySQL")
        selector.resize(480, 180)
        form = QFormLayout(selector)
        libro = QComboBox()
        libro.addItem("Compras (RCE)", "rce")
        libro.addItem("Ventas (RVIE)", "rvie")
        periodo = QLineEdit(date.today().strftime("%Y%m"))
        periodo.setMaxLength(6)
        form.addRow("Registro:", libro)
        form.addRow("Período tributario (AAAAMM):", periodo)
        note = QLabel("Solo documentos con período asignado. No se consulta SUNAT.")
        note.setWordWrap(True)
        form.addRow(note)
        actions = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        actions.button(QDialogButtonBox.StandardButton.Ok).setText("Consultar")
        actions.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        actions.accepted.connect(selector.accept)
        actions.rejected.connect(selector.reject)
        form.addRow(actions)
        while selector.exec() == QDialog.DialogCode.Accepted:
            p, l = periodo.text().strip(), libro.currentData()
            if not re.fullmatch(r"[0-9]{4}(0[1-9]|1[0-2])", p):
                QMessageBox.warning(self, "Período", "Ingresa un período válido en formato AAAAMM.")
                continue
            try:
                consulta = preparar_consulta_local(self.api.comprobantes_contables(self._empresa_id, l, p), l, p)
            except (SunatApiError, ValueError) as exc:
                QMessageBox.warning(self, "Comprobantes registrados", str(exc))
                continue
            SireConsultaDialog(consulta, self, api=self.api, empresa_id=self._empresa_id).exec()
            break

    def _company_id(self):
        return self._empresa_id

    def _sync_controls(self):
        for control in (
            self.operation_combo,
            self.browse_button, self.template_button, self.filter_combo, self.table, self.registrados_button,
        ):
            control.setEnabled(not self._busy)
        self.preview_button.setEnabled(
            not self._busy and self._company_id() is not None and bool(self._contenido)
        )
        self.select_button.setEnabled(not self._busy and self._confirmable)
        self.clear_button.setEnabled(not self._busy and self._confirmable)
        self.confirm_button.setEnabled(
            not self._busy and self._confirmable and bool(self._seleccion)
        )
        self.selection_label.setText(f"{len(self._seleccion)} filas autorizadas")

    def _start_task(self, kind, action, message):
        if self._busy:
            return
        self._busy = True
        self._pending_kind = kind
        self.status.setText(message)
        self._sync_controls()
        self.busy_changed.emit(True)
        self._task = _ApiTask(action)
        self._task.signals.result.connect(self._task_success)
        self._task.signals.error.connect(self._task_error)
        QThreadPool.globalInstance().start(self._task)

    def _finish_task(self):
        kind = self._pending_kind
        self._pending_kind = None
        self._busy = False
        self._task = None
        self.busy_changed.emit(False)
        return kind

    @Slot(object)
    def _task_success(self, result):
        kind = self._finish_task()
        # Una confirmación debe informar qué filas quedaron efectivamente guardadas.
        if not isinstance(result, dict) or not isinstance(result.get("filas"), list):
            self._handle_error(kind, "La API devolvió un resultado no válido.")
            return
        if kind == "previsualizar" and result.get("seleccion_filas_disponible") is not True:
            self._handle_error(
                kind, "El backend no admite la selección segura de filas. "
                "Actualiza y reinicia la API antes de importar."
            )
            return
        if kind == "confirmar":
            imported = result.get("filas_importadas")
            if not isinstance(imported, list) or len(imported) != result.get("importados"):
                self._handle_error(kind, "No se pudo verificar el resultado de la importación.")
                return
        self._resultado = result
        self._confirmable = kind == "previsualizar"
        self._seleccion = (
            filas_elegibles(result, self.operation_combo.currentData())
            if self._confirmable else set()
        )
        self.filter_combo.setCurrentIndex(0)
        self._render_table()
        if self._confirmable:
            self.status.setText(
                "No se ha guardado ningún comprobante. Revisa los datos y "
                "desmarca las filas que no deseas importar. Doble clic para ver el detalle."
            )
        else:
            self.status.setText(
                f"Importación finalizada: {result['importados']} comprobante(s) guardado(s). "
                "Los demás no se importaron. Previsualiza nuevamente para iniciar otro lote."
            )
        self._sync_controls()

    @Slot(str)
    def _task_error(self, message):
        self._handle_error(self._finish_task(), message)

    def _handle_error(self, kind, message):
        self._reset_review()
        if kind == "confirmar":
            message += (
                " No reintentes directamente: previsualiza de nuevo para comprobar "
                "qué registros existen antes de confirmar."
            )
        self.status.setText(message)
        self._sync_controls()

    def _reset_review(self):
        self._resultado = {}
        self._seleccion.clear()
        self._confirmable = False
        self.summary.setText("Sin previsualización.")
        self.table.setRowCount(0)
        self._sync_controls()

    def _choose_file(self):
        filename, _ = QFileDialog.getOpenFileName(
            self, "Seleccionar comprobantes", "", "Comprobantes (*.xlsx *.csv)"
        )
        if filename:
            self._load_file(filename)

    def _load_file(self, filename):
        self._filename = ""
        self._contenido = b""
        self.file_display.clear()
        self.file_display.setToolTip("")
        self._reset_review()
        path = Path(filename)
        try:
            if path.suffix.lower() not in {".csv", ".xlsx"}:
                raise ValueError("Formato no permitido. Selecciona un CSV o XLSX.")
            with path.open("rb") as stream:
                content = stream.read(MAX_FILE_SIZE + 1)
            if not content or len(content) > MAX_FILE_SIZE:
                raise ValueError("El archivo está vacío o supera los 10 MB.")
        except (OSError, ValueError) as error:
            self.status.setText(f"No se pudo abrir el archivo: {error}")
            return
        self._filename = path.name
        self._contenido = content
        self.file_display.setText(path.name)
        self.file_display.setToolTip(str(path))
        self.status.setText("Archivo cargado. Pulsa Previsualizar y validar.")
        self._sync_controls()

    def _save_template(self):
        dialog = QFileDialog(self, "Guardar plantilla")
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setNameFilter("CSV (*.csv)")
        dialog.setDefaultSuffix("csv")
        dialog.selectFile("comprobantes.csv")
        if not dialog.exec():
            return
        path = Path(dialog.selectedFiles()[0])
        if path.suffix.lower() != ".csv":
            self.status.setText("La plantilla debe guardarse con extensión .csv.")
            return
        try:
            with path.open("w", newline="", encoding="utf-8-sig") as stream:
                csv.writer(stream, delimiter=";").writerow(COLUMNAS_PLANTILLA)
        except OSError as error:
            self.status.setText(f"No se pudo guardar la plantilla: {error}")
            return
        self.status.setText(
            "Plantilla guardada. Completa las filas con VENTA o COMPRA, fechas DD/MM/AAAA, "
            "códigos y documentos como texto e importes; puedes guardarla como XLSX."
        )

    def _preview(self):
        if self._busy or not self._contenido or self._company_id() is None:
            return
        self._reset_review()
        empresa, filename, content = self._company_id(), self._filename, self._contenido
        self._start_task(
            "previsualizar", lambda: self.api.previsualizar_importacion(empresa, filename, content),
            "Validando archivo y buscando duplicados en Syscontable...",
        )

    def _operation_changed(self):
        if self._confirmable:
            self._seleccion.intersection_update(
                filas_elegibles(self._resultado, self.operation_combo.currentData())
            )
            self._render_table()
            self.status.setText(
                "Operación cambiada. Marca las filas de esta operación o pulsa "
                "Seleccionar válidos para autorizarlas."
            )

    def _select_all(self):
        if self._confirmable and not self._busy:
            self._seleccion = filas_elegibles(self._resultado, self.operation_combo.currentData())
            self._render_table()

    def _clear_selection(self):
        if self._confirmable and not self._busy:
            self._seleccion.clear()
            self._render_table()

    def _row_status(self, row):
        if "filas_importadas" in self._resultado:
            if row["fila"] in self._imported_rows:
                return "IMPORTADO"
            if row["estado"] == "VALIDO":
                return "NO_IMPORTADO"
        return row["estado"]

    def _render_table(self):
        self._imported_rows = set(self._resultado.get("filas_importadas", []))
        eligible = filas_elegibles(self._resultado, self.operation_combo.currentData())
        requested = self.filter_combo.currentData()
        rows = [
            row for row in self._resultado.get("filas", [])
            if requested is None or self._row_status(row) == requested
        ]
        self.table.blockSignals(True)
        self.table.setUpdatesEnabled(False)
        try:
            self.table.setRowCount(0)
            self.table.setRowCount(len(rows))
            for index, row in enumerate(rows):
                number = row["fila"]
                data = row.get("datos") or {}
                code = self._row_status(row)
                label, color = ESTADOS.get(code, (code, "#94a3b3"))
                errors = "; ".join(row.get("errores") or [])
                if self._confirmable and code == "VALIDO" and number not in eligible:
                    errors = "Fuera de la operación seleccionada."
                check = QTableWidgetItem()
                check.setData(Qt.ItemDataRole.UserRole, number)
                if self._confirmable and number in eligible:
                    check.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
                    check.setCheckState(Qt.CheckState.Checked if number in self._seleccion else Qt.CheckState.Unchecked)
                else:
                    check.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                self.table.setItem(index, 0, check)
                document = f"{data.get('serie', '')}-{data.get('numero', '')}" if data else ""
                values = (
                    number, label, data.get("tipo_operacion"), document, data.get("codigo_moneda"),
                    data.get("importe_total"), errors, data.get("tipo_comprobante"), data.get("fecha_emision"),
                    data.get("numero_documento_contraparte"), data.get("razon_social_contraparte"), data.get("periodo_tributario") or "Sin asignar",
                )
                for col, value in enumerate(values, start=1):
                    display = "" if value is None else str(value)
                    item = QTableWidgetItem(display)
                    item.setToolTip(display)
                    if col == 2:
                        item.setForeground(QColor(color))
                    if col == 6:
                        item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    self.table.setItem(index, col, item)
        finally:
            self.table.setUpdatesEnabled(True)
            self.table.blockSignals(False)
        if self._resultado:
            result = self._resultado
            self.summary.setText(
                f"Total: {result.get('total_filas', 0)}   ·   Válidos: {result.get('validos', 0)}"
                f"   ·   Errores: {result.get('errores', 0)}"
                f"   ·   Duplicados BD: {result.get('duplicados_bd', 0)}"
                f"   ·   Duplicados archivo: {result.get('duplicados_archivo', 0)}"
                + (f"   ·   Importados: {result['importados']}" if "importados" in result else "")
            )
        self._sync_controls()

    def _item_changed(self, item):
        if self._busy or not self._confirmable or item.column() != 0:
            return
        number = item.data(Qt.ItemDataRole.UserRole)
        if number not in filas_elegibles(self._resultado, self.operation_combo.currentData()):
            return
        if item.checkState() == Qt.CheckState.Checked:
            self._seleccion.add(number)
        else:
            self._seleccion.discard(number)
        self._sync_controls()

    def _show_detail(self, row, _column):
        item = self.table.item(row, 0)
        if item is None:
            return
        number = item.data(Qt.ItemDataRole.UserRole)
        entry = next((r for r in self._resultado.get("filas", []) if r["fila"] == number), None)
        if entry is None:
            return
        data = entry.get("datos") or {}
        lines = [f"Estado: {ESTADOS.get(self._row_status(entry), ('Desconocido', ''))[0]}"]
        lines.extend(f"{key.replace('_', ' ').capitalize()}: {data[key]}" for key in COLUMNAS_PLANTILLA if data.get(key) is not None)
        lines.extend(entry.get("errores") or [])
        dialog = QMessageBox(self)
        dialog.setWindowTitle(f"Detalle de la fila {number}")
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText("\n".join(lines))
        dialog.exec()

    def _confirm(self):
        if self._busy or not self._confirmable or self._company_id() is None:
            return
        rows = sorted(self._seleccion & filas_elegibles(self._resultado, self.operation_combo.currentData()))
        if not rows:
            return
        empresa, filename, content = self._company_id(), self._filename, self._contenido
        question = QMessageBox(self)
        question.setWindowTitle("Confirmar importación")
        question.setTextFormat(Qt.TextFormat.PlainText)
        question.setText(
            f"Se guardarán {len(rows)} comprobante(s) autorizados del archivo "
            f"{filename} en {self._empresa_label}.\n\n"
            "No se enviarán datos a SUNAT. ¿Confirmas la importación?"
        )
        question.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        question.setDefaultButton(QMessageBox.StandardButton.No)
        if question.exec() != QMessageBox.StandardButton.Yes:
            return
        self._start_task(
            "confirmar", lambda: self.api.confirmar_importacion(empresa, filename, content, rows),
            "Guardando los comprobantes autorizados...",
        )
