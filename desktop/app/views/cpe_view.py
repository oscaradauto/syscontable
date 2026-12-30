"""Consulta individual de CPE. No modifica comprobantes locales ni SUNAT."""
from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal, Slot
from PySide6.QtWidgets import (
    QComboBox, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from backend.app.core.cpe import (
    TIPOS_CPE, ESTADOS_CP, ESTADOS_RUC, CONDICIONES_RUC,
    etiqueta_estado, normalizar_respuesta_cpe, preparar_consulta_cpe,
)
from desktop.app.services.sunat_api_client import SunatApiError


class _ConsultaSignals(QObject):
    result = Signal(object)
    error = Signal(str)


class _ConsultaTask(QRunnable):
    def __init__(self, api, empresa_id, datos):
        super().__init__()
        self.api, self.empresa_id, self.datos = api, empresa_id, datos
        self.signals = _ConsultaSignals()

    def run(self):
        try:
            result = self.api.consultar_validez_cpe(self.empresa_id, self.datos)
            result = normalizar_respuesta_cpe(result)
        except (SunatApiError, ValueError) as error:
            self.signals.error.emit(str(error))
        except Exception:
            self.signals.error.emit("No se pudo completar la consulta CPE.")
        else:
            self.signals.result.emit(result)


def _label(text="", name=None):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    if name:
        label.setObjectName(name)
    return label


def _panel(title):
    panel = QFrame()
    panel.setObjectName("panel")
    layout = QVBoxLayout(panel)
    layout.setContentsMargins(18, 14, 18, 14)
    layout.setSpacing(10)
    heading = _label(title)
    heading.setStyleSheet("font-weight: 750; font-size: 12pt;")
    layout.addWidget(heading)
    return panel, layout


class CpeView(QWidget):
    busy_changed = Signal(bool)

    def __init__(self, empresa_id, api_client, parent=None):
        super().__init__(parent)
        self.empresa_id = empresa_id
        self.api = api_client
        self._busy = False
        self._task = None
        self._build_ui()
        self._reset_result()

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
        self.scroll = scroll
        page = QWidget()
        scroll.setWidget(page)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(14)
        layout.addWidget(_label("Consulta de CPE", "pageTitle"))
        layout.addWidget(_label(
            "Verifica un comprobante electrónico en SUNAT. No emite, anula ni modifica registros.",
            "subtitle"))

        panel, content = _panel("Datos del comprobante")
        content.addWidget(_label(
            "Ingresa los datos exactos del documento del proveedor o de tu empresa. "
            "El importe corresponde al total del documento, no al saldo ni al importe contable.",
            "muted"))
        form = QFormLayout()
        form.setVerticalSpacing(9)
        self.ruc = QLineEdit()
        self.ruc.setPlaceholderText("11 dígitos")
        self.tipo = QComboBox()
        for code, name in TIPOS_CPE.items():
            self.tipo.addItem(f"{name} ({code})", code)
        self.serie = QLineEdit()
        self.serie.setPlaceholderText("Ej. F001")
        self.numero = QLineEdit()
        self.numero.setPlaceholderText("Hasta 8 dígitos")
        self.fecha = QLineEdit()
        self.fecha.setPlaceholderText("dd/mm/aaaa")
        self.monto = QLineEdit()
        self.monto.setPlaceholderText("Ej. 118.00")
        for title, widget in (
            ("RUC del emisor:", self.ruc), ("Tipo de comprobante:", self.tipo),
            ("Serie:", self.serie), ("Correlativo:", self.numero),
            ("Fecha de emisión:", self.fecha), ("Importe total:", self.monto),
        ):
            form.addRow(title, widget)
        content.addLayout(form)
        self.inputs = (self.ruc, self.serie, self.numero, self.fecha, self.monto)
        for field in self.inputs:
            field.textChanged.connect(self._reset_result)
        self.tipo.currentIndexChanged.connect(self._reset_result)
        actions = QHBoxLayout()
        self.clear_button = QPushButton("Limpiar")
        self.clear_button.clicked.connect(self.limpiar)
        self.consult_button = QPushButton("Consultar validez")
        self.consult_button.setObjectName("primary")
        self.consult_button.clicked.connect(self.consultar)
        actions.addWidget(self.consult_button, 1)
        actions.addWidget(self.clear_button)
        content.addLayout(actions)
        layout.addWidget(panel)

        result_panel, result_layout = _panel("Resultado SUNAT")
        self.status = _label()
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        result_layout.addWidget(self.status)
        states = QFormLayout()
        self.estado_cp, self.estado_ruc, self.condicion = (_label("—") for _ in range(3))
        for label, widget in (
            ("Comprobante:", self.estado_cp), ("Estado RUC del emisor:", self.estado_ruc),
            ("Domicilio fiscal:", self.condicion),
        ):
            widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            states.addRow(label, widget)
        result_layout.addLayout(states)
        self.observaciones = _label("—")
        self.observaciones.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        result_layout.addWidget(_label("Observaciones de SUNAT"))
        result_layout.addWidget(self.observaciones)
        result_layout.addWidget(_label(
            "El estado aceptado no garantiza por sí solo la validez tributaria de la operación. "
            "Revisa el RUC, el domicilio y las observaciones.", "muted"))
        layout.addWidget(result_panel)
        layout.addStretch()

    @Slot()
    def _reset_result(self):
        if self._busy:
            return
        self._set_status("Completa los datos para consultar.", "#94a3b3")
        for label in (self.estado_cp, self.estado_ruc, self.condicion, self.observaciones):
            label.setText("—")

    def _set_status(self, text, color):
        self.status.setText(text)
        self.status.setStyleSheet(f"font-weight: 700; color: {color};")

    def limpiar(self):
        if self._busy:
            return
        for field in self.inputs:
            field.clear()
        self.tipo.setCurrentIndex(0)
        self._reset_result()
        self.ruc.setFocus()

    def consultar(self):
        if self._busy:
            return
        self._reset_result()
        try:
            datos = preparar_consulta_cpe(
                self.ruc.text(), self.tipo.currentData(), self.serie.text(),
                self.numero.text(), self.fecha.text(), self.monto.text())
        except ValueError as error:
            self._set_status(str(error), "#f0b966")
            self.scroll.ensureWidgetVisible(self.status)
            return
        self._set_busy(True)
        self._set_status("Consultando validez en SUNAT...", "#4da6ff")
        self.scroll.ensureWidgetVisible(self.status)
        self._task = _ConsultaTask(self.api, self.empresa_id, datos)
        self._task.signals.result.connect(self._show_result)
        self._task.signals.error.connect(self._show_error)
        QThreadPool.globalInstance().start(self._task)

    def _set_busy(self, busy):
        self._busy = busy
        for widget in (*self.inputs, self.tipo, self.consult_button, self.clear_button):
            widget.setEnabled(not busy)
        self.consult_button.setText("Consultando..." if busy else "Consultar validez")
        self.busy_changed.emit(busy)

    @Slot(object)
    def _show_result(self, result):
        self._task = None
        self._set_busy(False)
        if not result["success"]:
            code = f" · Código {result['errorCode']}" if result.get("errorCode") else ""
            self._set_status(f"SUNAT no completó la consulta{code}. {result['message']}".strip(),
                             "#f0b966")
            self.scroll.ensureWidgetVisible(self.status)
            return
        data = result["data"]
        cp, ruc, cond = data["estadoCp"], data["estadoRuc"], data["condDomiRuc"]
        obs = data["observaciones"]
        self.estado_cp.setText(etiqueta_estado(ESTADOS_CP, cp))
        self.estado_ruc.setText(etiqueta_estado(ESTADOS_RUC, ruc))
        self.condicion.setText(etiqueta_estado(CONDICIONES_RUC, cond))
        self.observaciones.setText("\n".join(f"• {item}" for item in obs) if obs else
                                    "SUNAT no reportó observaciones.")
        if cp == "1" and ruc == "00" and cond == "00" and not obs:
            self._set_status("Consulta completada · CPE aceptado", "#38c995")
        else:
            self._set_status("Consulta completada · Revisa los estados y observaciones.", "#f0b966")
        self.scroll.ensureWidgetVisible(self.status)

    @Slot(str)
    def _show_error(self, message):
        self._task = None
        self._set_busy(False)
        self._set_status(
            f"No se pudo consultar: {message}\n"
            "Si SUNAT rechaza la autenticación, verifica que las credenciales API de esta empresa "
            "tengan habilitado el servicio de consulta integrada CPE.", "#f0b966")
        self.scroll.ensureWidgetVisible(self.status)
