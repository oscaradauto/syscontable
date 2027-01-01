"""Consulta SIRE con resumen anual y detalle mensual, sin modificar SUNAT."""
from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal, Slot
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QFrame, QHBoxLayout, QHeaderView,
    QLabel, QPushButton, QScrollArea, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from desktop.app.services.sire_periodos import (
    PRESENTADO, NO_PRESENTADO, OTRO, categoria_estado, normalizar_periodos_sire,
)
from desktop.app.services.sunat_api_client import SunatApiError
from desktop.app.views.sire_propuesta_view import SirePropuestaDialog, SireRegistroDialog


COLORES = {PRESENTADO: "#38c995", NO_PRESENTADO: "#f0b966", OTRO: "#aab8c7"}


class _ConsultaSignals(QObject):
    result = Signal(object)
    error = Signal(str)


class _ConsultaTask(QRunnable):
    def __init__(self, api, empresa_id, libro):
        super().__init__()
        self.api = api
        self.empresa_id = empresa_id
        self.libro = libro
        self.signals = _ConsultaSignals()

    def run(self):
        try:
            resultado = self.api.consultar_periodos_sire(self.empresa_id, self.libro)
            consulta = normalizar_periodos_sire(resultado)
        except (SunatApiError, ValueError) as error:
            self.signals.error.emit(str(error))
        except Exception:
            self.signals.error.emit("No se pudo completar la consulta de períodos SIRE.")
        else:
            self.signals.result.emit(consulta)


class SirePeriodosView(QWidget):
    """Permite elegir el libro y navegar por ejercicios sin nuevas peticiones."""

    busy_changed = Signal(bool)

    def __init__(self, empresa_id, api_client, parent=None, *, seleccionar_cpe=None):
        super().__init__(parent)
        self.empresa_id = empresa_id
        self.api = api_client
        self.seleccionar_cpe = seleccionar_cpe
        self._ejercicios = ()
        self._libro_resultado = None
        self._anio_preferido = None
        self._busy = False
        self._task = None
        self._build_ui()
        self._clear_results()

    @property
    def is_busy(self):
        return self._busy

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll)
        page = QWidget()
        scroll.setWidget(page)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(14)

        title = QLabel("Traer comprobantes desde SIRE" if self.seleccionar_cpe else "SIRE · RVIE / RCE")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        subtitle = QLabel("Selecciona compras o ventas, consulta períodos y elige el mes que deseas cargar en CPE." if self.seleccionar_cpe else "Consulta y preparación tributaria de ventas y compras por ejercicio y período, sin envío. La certificación de envíos reales y la presentación definitiva quedan pendientes.")
        subtitle.setWordWrap(True)
        subtitle.setObjectName("subtitle")
        layout.addWidget(subtitle)

        controls = QHBoxLayout()
        self.book_combo = QComboBox()
        self.book_combo.addItem("Ventas · RVIE" if self.seleccionar_cpe else "RVIE · Registro de Ventas", "rvie")
        self.book_combo.addItem("Compras · RCE" if self.seleccionar_cpe else "RCE · Registro de Compras", "rce")
        self.book_combo.currentIndexChanged.connect(self._book_changed)
        controls.addWidget(QLabel("Libro:"))
        controls.addWidget(self.book_combo, 1)
        self.sire_button = QPushButton("Consultar períodos")
        self.sire_button.setObjectName("primary")
        self.sire_button.clicked.connect(self.consultar)
        controls.addWidget(self.sire_button)
        layout.addLayout(controls)

        self.sire_message = QLabel("Selecciona RVIE o RCE para iniciar la consulta.")
        self.sire_message.setObjectName("muted")
        self.sire_message.setWordWrap(True)
        self.sire_message.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.sire_message)

        self.annual_panel = QFrame()
        self.annual_panel.setObjectName("panel")
        annual = QVBoxLayout(self.annual_panel)
        annual.setContentsMargins(14, 12, 14, 12)
        annual.setSpacing(8)
        header = QHBoxLayout()
        header.addWidget(self._heading("Ejercicios"))
        header.addStretch()
        hint = QLabel("Selecciona un año para ver el detalle")
        hint.setObjectName("muted")
        header.addWidget(hint)
        annual.addLayout(header)
        self.sire_table = self._table([
            "Ejercicio", "Estado anual", "Períodos", "Presentados", "No presentados", "Otros"
        ])
        self.sire_table.setMinimumHeight(116)
        self.sire_table.setMaximumHeight(250)
        ah = self.sire_table.horizontalHeader()
        for column in (0, 2, 3, 4, 5):
            ah.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        ah.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.sire_table.itemSelectionChanged.connect(self._year_changed)
        annual.addWidget(self.sire_table)
        layout.addWidget(self.annual_panel)

        self.detail_panel = QFrame()
        self.detail_panel.setObjectName("panel")
        detail = QVBoxLayout(self.detail_panel)
        detail.setContentsMargins(14, 12, 14, 12)
        detail.setSpacing(8)
        detail_controls = QHBoxLayout()
        self.detail_title = self._heading("Detalle mensual")
        detail_controls.addWidget(self.detail_title)
        detail_controls.addStretch()
        self.filter_combo = QComboBox()
        self.filter_combo.addItem("Todos los estados", None)
        self.filter_combo.addItem("Presentados", PRESENTADO)
        self.filter_combo.addItem("No presentados", NO_PRESENTADO)
        self.filter_combo.addItem("Otros / sin descripción", OTRO)
        self.filter_combo.currentIndexChanged.connect(self._render_detail)
        detail_controls.addWidget(self.filter_combo)
        detail.addLayout(detail_controls)
        self.detail_summary = QLabel("")
        self.detail_summary.setObjectName("muted")
        self.detail_summary.setWordWrap(True)
        self.detail_summary.setTextFormat(Qt.TextFormat.PlainText)
        detail.addWidget(self.detail_summary)
        self.month_table = self._table(["Período", "Mes", "Código de estado", "Estado SUNAT"])
        self.month_table.setMinimumHeight(164)
        mh = self.month_table.horizontalHeader()
        for column in (0, 1, 2):
            mh.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        mh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        detail.addWidget(self.month_table, 1)
        self.propuesta_button = QPushButton("Revisar propuesta del período seleccionado")
        if self.seleccionar_cpe:
            self.propuesta_button.setObjectName("primary")
        self.propuesta_button.setEnabled(False)
        self.propuesta_button.clicked.connect(self._open_propuesta)
        self.month_table.itemSelectionChanged.connect(self._update_propuesta_button)
        self.month_table.itemDoubleClicked.connect(self._open_propuesta)
        detail.addWidget(self.propuesta_button)
        layout.addWidget(self.detail_panel, 1)

    @staticmethod
    def _heading(text):
        heading = QLabel(text)
        heading.setStyleSheet("font-weight: 750; font-size: 12pt; background: transparent;")
        return heading

    @staticmethod
    def _table(headers):
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setAlternatingRowColors(True)
        table.verticalHeader().hide()
        table.verticalHeader().setDefaultSectionSize(29)
        return table

    @staticmethod
    def _item(value, center=False, categoria=None, bold=False, tooltip=None):
        item = QTableWidgetItem(str(value))
        item.setToolTip(tooltip or str(value))
        if center:
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        if categoria:
            item.setForeground(QColor(COLORES[categoria]))
        if bold:
            font = item.font()
            font.setBold(True)
            item.setFont(font)
        return item

    def _selected_year(self):
        row = self.sire_table.currentRow()
        return self._ejercicios[row] if 0 <= row < len(self._ejercicios) else None

    def _clear_results(self):
        self._ejercicios = ()
        self._libro_resultado = None
        self.sire_table.blockSignals(True)
        self.sire_table.setRowCount(0)
        self.sire_table.clearSelection()
        self.sire_table.blockSignals(False)
        self.month_table.setRowCount(0)
        self.annual_panel.hide()
        self.detail_panel.hide()

    def _book_changed(self):
        self._clear_results()
        self._anio_preferido = None
        self.sire_message.setText(f"Pulsa Consultar períodos para cargar {self.book_combo.currentText()}.")

    def consultar(self):
        if self._busy:
            return
        libro = self.book_combo.currentData()
        seleccionado = self._selected_year()
        self._anio_preferido = seleccionado.anio if seleccionado and libro == self._libro_resultado else None
        self._clear_results()
        self._set_busy(True)
        self.sire_message.setText(f"Consultando {self.book_combo.currentText()} en SUNAT...")
        self._task = _ConsultaTask(self.api, self.empresa_id, libro)
        self._task.signals.result.connect(self._show_result)
        self._task.signals.error.connect(self._show_error)
        QThreadPool.globalInstance().start(self._task)

    def _set_busy(self, busy):
        self._busy = busy
        self.book_combo.setEnabled(not busy)
        self.sire_button.setEnabled(not busy)
        self.sire_button.setText("Consultando..." if busy else "Consultar períodos")
        self.busy_changed.emit(busy)

    @Slot(object)
    def _show_result(self, consulta):
        self._task = None
        self._set_busy(False)
        self._libro_resultado = self.book_combo.currentData()
        self._ejercicios = consulta.ejercicios
        nombre = self.book_combo.currentText()
        total = sum(len(e.periodos) for e in self._ejercicios)
        aviso = ""
        if consulta.omitidos or consulta.repetidos or consulta.conflictos:
            aviso = (
                f" Aviso: {consulta.omitidos} entradas no reconocidas, "
                f"{consulta.repetidos} repetidas y {consulta.conflictos} conflictos de estado."
            )
        if not self._ejercicios:
            self.sire_message.setText(
                f"No se encontraron ejercicios ni períodos reconocibles para {nombre}." + aviso
            )
            return
        self.sire_message.setText(
            f"{nombre}: {len(self._ejercicios)} ejercicio(s) y {total} período(s) informados por SUNAT." + aviso
        )
        self.sire_table.blockSignals(True)
        try:
            self.sire_table.setRowCount(len(self._ejercicios))
            for fila, ejercicio in enumerate(self._ejercicios):
                anual = ejercicio.estado or "No informado"
                valores = [
                    self._item(ejercicio.anio, center=True, bold=True),
                    self._item(anual, categoria=categoria_estado(anual)),
                    self._item(len(ejercicio.periodos), center=True),
                    self._item(ejercicio.cantidad(PRESENTADO), center=True, categoria=PRESENTADO),
                    self._item(ejercicio.cantidad(NO_PRESENTADO), center=True, categoria=NO_PRESENTADO),
                    self._item(ejercicio.cantidad(OTRO), center=True),
                ]
                for columna, item in enumerate(valores):
                    self.sire_table.setItem(fila, columna, item)
        finally:
            self.sire_table.blockSignals(False)
        self.sire_table.setFixedHeight(min(250, max(116, 40 + len(self._ejercicios) * 29)))
        self.annual_panel.show()
        self.detail_panel.show()
        index = next((i for i, e in enumerate(self._ejercicios) if e.anio == self._anio_preferido), 0)
        self.sire_table.setCurrentCell(index, 0)
        self.sire_table.selectRow(index)
        self._year_changed()

    @Slot(str)
    def _show_error(self, message):
        self._task = None
        self._clear_results()
        self._set_busy(False)
        self.sire_message.setText(f"No se pudo consultar SIRE: {message}")

    def _year_changed(self):
        self.filter_combo.blockSignals(True)
        self.filter_combo.setCurrentIndex(0)
        self.filter_combo.blockSignals(False)
        self._render_detail()

    def _render_detail(self):
        ejercicio = self._selected_year()
        self.month_table.setRowCount(0)
        if ejercicio is None:
            self.detail_title.setText("Detalle mensual")
            self.detail_summary.setText("Selecciona un ejercicio.")
            self.filter_combo.setEnabled(False)
            return
        self.detail_title.setText(f"Detalle mensual de {ejercicio.anio}")
        self.filter_combo.setEnabled(bool(ejercicio.periodos))
        categoria = self.filter_combo.currentData()
        periodos = [p for p in ejercicio.periodos if categoria is None or p.categoria == categoria]
        if not ejercicio.periodos:
            self.detail_summary.setText("SUNAT no informó períodos para este ejercicio.")
        else:
            self.detail_summary.setText(
                f"Mostrando {len(periodos)} de {len(ejercicio.periodos)} períodos informados. "
                f"{ejercicio.cantidad(PRESENTADO)} presentados · "
                f"{ejercicio.cantidad(NO_PRESENTADO)} no presentados · "
                f"{ejercicio.cantidad(OTRO)} otros."
            )
        self.month_table.setRowCount(len(periodos))
        for fila, periodo in enumerate(periodos):
            valores = [
                self._item(periodo.codigo, center=True, bold=True),
                self._item(periodo.mes),
                self._item(periodo.codigo_estado or "—", center=True),
                self._item(periodo.estado, categoria=periodo.categoria, tooltip=periodo.observacion or None),
            ]
            for columna, item in enumerate(valores):
                self.month_table.setItem(fila, columna, item)
        if periodos:
            self.month_table.selectRow(0)
        self._update_propuesta_button()

    def _update_propuesta_button(self):
        row = self.month_table.currentRow()
        cell = self.month_table.item(row, 3) if row >= 0 else None
        categoria = categoria_estado(cell.text()) if cell else OTRO
        labels = {PRESENTADO: "Consultar registro presentado",
                  NO_PRESENTADO: "Revisar propuesta del período seleccionado"}
        if self.seleccionar_cpe:
            labels = {PRESENTADO: "Descargar registro presentado", NO_PRESENTADO: "Descargar propuesta no presentada"}
        self.propuesta_button.setText(labels.get(categoria, "Selecciona un período con estado conocido"))
        self.propuesta_button.setEnabled(not self._busy and categoria in labels and
                                        self.month_table.item(row, 0) is not None)

    def _open_propuesta(self, *_):
        if self._busy:
            return
        row = self.month_table.currentRow()
        cell = self.month_table.item(row, 0) if row >= 0 else None
        estado = self.month_table.item(row, 3) if row >= 0 else None
        if cell is None or estado is None:
            return
        categoria = categoria_estado(estado.text())
        libro = self.book_combo.currentData()
        if categoria == PRESENTADO:
            dialog = SireRegistroDialog(self.api, self.empresa_id, libro, cell.text(), self)
        elif categoria == NO_PRESENTADO:
            dialog = SirePropuestaDialog(self.api, self.empresa_id, libro, cell.text(), estado.text(), self)
        else:
            return
        dialog.abrir_al_terminar = True
        if self.seleccionar_cpe is not None:
            dialog.seleccionar_cpe = self.seleccionar_cpe
            dialog.modo_cpe()
        resultado = dialog.exec()
        if self.seleccionar_cpe is not None and resultado == QDialog.DialogCode.Accepted:
            self.parentWidget().accept()
