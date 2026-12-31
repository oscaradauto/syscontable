"""Consulta y exportación del mayor, balance y reconocimientos comerciales."""
from datetime import date
from decimal import Decimal
from html import escape
from pathlib import Path

from PySide6.QtCore import QThreadPool, Qt, Signal, Slot
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFileDialog, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from backend.app.core.informes_contables import validar_rango, ALCANCE
from desktop.app.services.informes_contables_export import (
    VISTAS, MONTOS, filas_informe, valor_columna, guardar_informes_excel,
)
from desktop.app.views.comprobante_import_view import _ApiTask

PAGE = 150


def _label(text="", name=None):
    widget = QLabel()
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(True)
    widget.setText(text)
    if name:
        widget.setObjectName(name)
    return widget


def _dinero(value):
    return f"{Decimal(value):,.2f}"


class InformesContablesView(QWidget):
    busy_changed = Signal(bool)

    def __init__(self, empresa_id, api, parent=None):
        super().__init__(parent)
        self.empresa_id, self.api = empresa_id, api
        self._resultado = None
        self._filas = []
        self._page = 0
        self._task = None
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(10)
        root.addWidget(_label("Informes contables", "pageTitle"))
        root.addWidget(_label("Libro Mayor, balance y cuentas comerciales a partir de los asientos registrados en MySQL.", "subtitle"))
        periodo = date.today().strftime("%Y%m")
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Desde (AAAAMM):"))
        self.desde = QLineEdit(periodo)
        self.desde.setMaxLength(6)
        bar.addWidget(self.desde, 1)
        bar.addWidget(QLabel("Hasta (AAAAMM):"))
        self.hasta = QLineEdit(periodo)
        self.hasta.setMaxLength(6)
        bar.addWidget(self.hasta, 1)
        self.consultar = QPushButton("Consultar informes")
        self.consultar.setObjectName("primary")
        bar.addWidget(self.consultar)
        root.addLayout(bar)
        self.resumen = _label("Selecciona hasta 12 meses y consulta.", "summary")
        root.addWidget(self.resumen)
        self.cobertura = _label("", "muted")
        self.cobertura.hide()
        root.addWidget(self.cobertura)
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Informe:"))
        self.vista = QComboBox()
        self.vista.addItems([titulo for titulo, _ in VISTAS])
        controls.addWidget(self.vista, 1)
        self.cuenta_label = QLabel("Cuenta:")
        controls.addWidget(self.cuenta_label)
        self.cuenta = QComboBox()
        self.cuenta.addItem("Todas las cuentas", None)
        controls.addWidget(self.cuenta, 1)
        root.addLayout(controls)
        self.nota = _label("", "muted")
        root.addWidget(self.nota)
        self.table = QTableWidget()
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().hide()
        self.table.itemDoubleClicked.connect(self._detalle)
        root.addWidget(self.table, 1)
        self.message = _label()
        root.addWidget(self.message)
        nav = QHBoxLayout()
        self.exportar = QPushButton("Exportar informes a Excel")
        nav.addWidget(self.exportar)
        nav.addStretch()
        self.prev = QPushButton("Anterior")
        self.page = QLabel()
        self.next = QPushButton("Siguiente")
        for w in (self.prev, self.page, self.next):
            nav.addWidget(w)
        root.addLayout(nav)
        self.desde.textChanged.connect(self.invalidar)
        self.hasta.textChanged.connect(self.invalidar)
        self.consultar.clicked.connect(self.cargar)
        self.vista.currentIndexChanged.connect(self._cambiar_vista)
        self.cuenta.currentIndexChanged.connect(self._cambiar_vista)
        self.prev.clicked.connect(lambda: self._nav(-1))
        self.next.clicked.connect(lambda: self._nav(1))
        self.exportar.clicked.connect(self._exportar)
        self._cambiar_vista()

    @property
    def is_busy(self):
        return self._task is not None

    def _rango_valido(self):
        try:
            validar_rango(self.desde.text(), self.hasta.text())
            return True
        except ValueError:
            return False

    def invalidar(self, *_):
        if self.is_busy:
            return
        self._resultado = None
        self.cuenta.blockSignals(True)
        self.cuenta.clear()
        self.cuenta.addItem("Todas las cuentas", None)
        self.cuenta.blockSignals(False)
        self.resumen.setText("Selecciona hasta 12 meses y consulta.")
        self.cobertura.hide()
        self.message.setText("")
        self._cambiar_vista()

    def _sync(self):
        libre = not self.is_busy
        for w in (self.desde, self.hasta, self.vista, self.cuenta, self.table):
            w.setEnabled(libre)
        self.consultar.setEnabled(libre and self._rango_valido())
        self.exportar.setEnabled(libre and self._resultado is not None and self._resultado["cuadrado"]
                                 and bool(self._resultado["balance"]))
        self.prev.setEnabled(libre and self._page > 0)
        self.next.setEnabled(libre and (self._page+1)*PAGE < len(self._filas))
        self.page.setText(f"{len(self._filas)} filas · Página {self._page+1}/{max(1,(len(self._filas)+PAGE-1)//PAGE)}")

    def _cambiar_vista(self, *_):
        vista = self.vista.currentIndex()
        if vista < 0:
            return
        self.cuenta_label.setVisible(vista == 1)
        self.cuenta.setVisible(vista == 1)
        self._filas = filas_informe(self._resultado, vista, self.cuenta.currentData()) if self._resultado else []
        self._page = 0
        notas = (
            "Saldos anteriores y finales del historial local, no saldos de apertura externos. Doble clic en una cuenta para ver su Mayor.",
            "Saldo acumulado por cuenta, incluyendo el historial local anterior al rango. Consulta una cuenta o todas.",
            "Importes reconocidos por ventas del rango. No representan saldos pendientes ni cobranza.",
            "Importes reconocidos por compras del rango. No representan saldos pendientes ni pagos.",
            "Neto positivo = deudor; negativo = acreedor. Un grupo sin cuentas registradas no equivale a stock o efectivo cero.",
        )
        nota = notas[vista]
        if self._resultado:
            r = self._resultado
            if vista == 0:
                t = r["totales"]
                nota += (f"  Anterior D/A: S/ {_dinero(t['anterior_deudor'])} / {_dinero(t['anterior_acreedor'])}."
                         f" Final D/A: S/ {_dinero(t['final_deudor'])} / {_dinero(t['final_acreedor'])}.")
            elif vista == 1 and self.cuenta.currentData():
                cuenta = next((f for f in r["balance"] if f["cuenta"] == self.cuenta.currentData()), None)
                if cuenta:
                    nota += (f"  Anterior D/A: S/ {_dinero(cuenta['anterior_deudor'])} / {_dinero(cuenta['anterior_acreedor'])}."
                             f" Final D/A: S/ {_dinero(cuenta['final_deudor'])} / {_dinero(cuenta['final_acreedor'])}.")
            elif vista in (2, 3):
                total = r["cartera_totales"]["VENTA" if vista == 2 else "COMPRA"]
                nota += f"  Total reconocido: S/ {_dinero(total)}."
        self.nota.setText(nota)
        self._render()

    def _render(self):
        _, cols = VISTAS[self.vista.currentIndex()]
        self.table.clearContents()
        self.table.setColumnCount(len(cols))
        self.table.setHorizontalHeaderLabels([label for _, label, _ in cols])
        for j, (_, _, width) in enumerate(cols):
            self.table.setColumnWidth(j, width)
        rows = self._filas[self._page*PAGE:(self._page+1)*PAGE]
        self.table.setRowCount(len(rows))
        for i, f in enumerate(rows):
            for j, (k, _, _) in enumerate(cols):
                val = valor_columna(f, k)
                text = _dinero(val) if k in MONTOS else str(val)
                item = QTableWidgetItem(text)
                item.setToolTip(escape(text))
                if k in MONTOS:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(i, j, item)
        self._sync()

    def _nav(self, delta):
        self._page += delta
        self._render()

    def _detalle(self, item):
        if self.vista.currentIndex() == 0 and self._resultado and not self.is_busy:
            codigo = self._filas[self._page*PAGE+item.row()]["cuenta"]
            self.cuenta.setCurrentIndex(self.cuenta.findData(codigo))
            self.vista.setCurrentIndex(1)

    def _start(self, fn, callback):
        self._task = _ApiTask(fn)
        self._task.signals.result.connect(callback)
        self._task.signals.error.connect(self._error)
        self._sync()
        self.busy_changed.emit(True)
        QThreadPool.globalInstance().start(self._task)

    def _finish(self):
        self._task = None
        self._sync()
        self.busy_changed.emit(False)

    def cargar(self):
        if self.is_busy or not self._rango_valido():
            return
        self.invalidar()
        self.message.setText("Consultando el Diario local...")
        desde, hasta = self.desde.text(), self.hasta.text()
        self._start(lambda: self.api.consultar_informes_contables(self.empresa_id, desde, hasta), self._consulta_done)

    @Slot(object)
    def _consulta_done(self, r):
        self._finish()
        if (not isinstance(r, dict) or r.get("empresa_id") != self.empresa_id
                or r.get("desde") != self.desde.text() or r.get("hasta") != self.hasta.text()
                or not isinstance(r.get("balance"), list) or not isinstance(r.get("movimientos"), list)
                or not isinstance(r.get("cartera"), list) or not isinstance(r.get("grupos"), list)):
            self.message.setText("Respuesta no corresponde a la empresa y rango consultados.")
            return
        self._resultado = r
        self.cuenta.blockSignals(True)
        for f in r["balance"]:
            self.cuenta.addItem(f"{f['cuenta']} · {f['nombre']}", f["cuenta"])
        self.cuenta.blockSignals(False)
        t = r["totales"]
        self.resumen.setText(
            f"{r['asientos_rango']} asientos en rango · {r['asientos_anteriores']} anteriores · "
            f"Debe S/ {_dinero(t['debe'])} · Haber S/ {_dinero(t['haber'])} · "
            + ("Cuadrado" if r["cuadrado"] and r["balance"] else
               "Sin asientos registrados" if not r["balance"] else "Revisar cuadratura"))
        self.cobertura.setText(
            f"Sin asiento en el rango: {r['pendientes_ventas']} ventas y {r['pendientes_compras']} compras. "
            f"Sin período explícito en la empresa: {r['sin_periodo']}. {ALCANCE}")
        self.cobertura.show()
        self.message.setText("")
        self._cambiar_vista()

    @Slot(str)
    def _error(self, msg):
        self._finish()
        self.message.setText(msg)

    def _exportar(self):
        if self.is_busy or not self._resultado or not self._resultado["cuadrado"] or not self._resultado["balance"]:
            return
        r = self._resultado
        path, _ = QFileDialog.getSaveFileName(self, "Exportar informes contables",
            f"Informes_{r['ruc']}_{r['desde']}_{r['hasta']}.xlsx", "Excel (*.xlsx)")
        if not path:
            return
        if Path(path).suffix.lower() != ".xlsx":
            path += ".xlsx"
        self.message.setText("Generando el Excel con todos los informes consultados...")
        self._start(lambda: guardar_informes_excel(path, r), self._export_done)

    @Slot(object)
    def _export_done(self, _):
        self._finish()
        self.message.setText("Informes exportados a Excel. Sin operaciones SUNAT.")
