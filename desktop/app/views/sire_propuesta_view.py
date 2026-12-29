"""Ventana de revisión SIRE. Las decisiones se exportan como borradores locales."""
import json
from base64 import b64decode
from io import BytesIO
from zipfile import is_zipfile
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMessageBox, QPushButton, QPlainTextEdit, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from desktop.app.services.sunat_api_client import SunatApiError


ESTADOS = {
    "COINCIDE": ("Coincide en campos comparados", "#38c995"),
    "DIFERENTE": ("Diferencias", "#f0b966"),
    "SOLO_SUNAT": ("Solo SUNAT", "#65a9f8"),
    "SOLO_LOCAL": ("Solo Syscontable", "#bcb8fa"),
    "REVISAR": ("Revisión manual", "#f0b966"),
}
DECISIONES = {
    "ACEPTAR": "Conservar todos los documentos de la propuesta SUNAT.",
    "COMPLEMENTAR": "Conservar la propuesta y considerar los comprobantes exclusivos de Syscontable como candidatos a agregar.",
    "REEMPLAZAR": "Considerar los comprobantes locales como candidatos al reemplazo de la propuesta completa.",
}
POR_PAGINA = 150


def generar_borrador(comparacion, decision, fuente):
    if decision not in DECISIONES:
        raise ValueError("Selecciona una decisión.")
    filas = comparacion["filas"]
    sunat = [d for f in filas for d in f["sunat"]]
    locales = [d for f in filas for d in f["local"]]
    exclusivos = [d for f in filas if f["estado"] == "SOLO_LOCAL" for d in f["local"]]
    return {
        "version": 1, "estado": "BORRADOR_NO_ENVIADO", "decision": decision,
        "fecha_revision_utc": datetime.now(timezone.utc).isoformat(),
        "empresa_id": comparacion["empresa_id"], "ruc": comparacion["ruc"],
        "libro": comparacion["libro"], "periodo": comparacion["periodo"], "fuente": fuente,
        "criterio_local": comparacion["criterio_local"], "conteos": comparacion["conteos"],
        "conservar_sunat": sunat if decision != "REEMPLAZAR" else [],
        "candidatos_locales": exclusivos if decision == "COMPLEMENTAR" else locales if decision == "REEMPLAZAR" else [],
        "comparacion": filas,
        "advertencia": "Borrador de revisión; no constituye un archivo de carga SUNAT, ni aceptación, ni presentación. "
        "Revisar diferencias, moneda, período tributario y campos no modelados antes de cualquier envío.",
    }


class _Signals(QObject):
    result = Signal(object)
    error = Signal(str)


class _Task(QRunnable):
    def __init__(self, fn, args):
        super().__init__()
        self.fn, self.args = fn, args
        self.signals = _Signals()

    def run(self):
        try:
            result = self.fn(*self.args)
        except (SunatApiError, OSError, ValueError) as exc:
            self.signals.error.emit(str(exc))
        except Exception:
            self.signals.error.emit("No fue posible completar la operación SIRE.")
        else:
            self.signals.result.emit(result)


class SirePropuestaDialog(QDialog):
    def __init__(self, api, empresa_id, libro, periodo, estado_periodo, parent=None):
        super().__init__(parent)
        self.api, self.empresa_id, self.libro, self.periodo = api, empresa_id, libro, periodo
        self._busy = False
        self._task = None
        self._comparison = None
        self._source = ""
        self._filtered = []
        self._page = 0
        self.setWindowTitle(f"Revisión de propuesta {libro.upper()} · {periodo}")
        self.resize(1180, 760)
        self.setMinimumSize(760, 550)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        title = QLabel(f"Propuesta {libro.upper()} · {periodo[:4]} / {periodo[4:]}")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        status = QLabel(f"Estado del período SUNAT: {estado_periodo}. Consulta y revisión local; no modifica SUNAT.")
        status.setWordWrap(True)
        status.setTextFormat(Qt.TextFormat.PlainText)
        status.setObjectName("muted")
        layout.addWidget(status)

        controls = QHBoxLayout()
        self.request_button = QPushButton("Solicitar descarga")
        self.request_button.setObjectName("primary")
        self.request_button.clicked.connect(self._request_ticket)
        controls.addWidget(self.request_button)
        self.ticket = QLineEdit()
        self.ticket.setPlaceholderText("Ticket SUNAT")
        self.ticket.setMaxLength(20)
        self.ticket.textChanged.connect(self._ticket_edited)
        controls.addWidget(self.ticket, 1)
        self.check_button = QPushButton("Consultar ticket y comparar")
        self.check_button.clicked.connect(self._consult_ticket)
        controls.addWidget(self.check_button)
        self.file_button = QPushButton("Abrir TXT / ZIP")
        self.file_button.setToolTip("Alternativa: archivo original de propuesta descargado desde SUNAT.")
        self.file_button.clicked.connect(self._open_file)
        controls.addWidget(self.file_button)
        layout.addLayout(controls)
        self.message = QLabel("Solicita la propuesta sin filtros o recupera un ticket existente. También puedes abrir el archivo original de SUNAT.")
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.message)

        filters = QHBoxLayout()
        self.summary = QLabel("Sin comparación")
        self.summary.setWordWrap(True)
        self.summary.setObjectName("muted")
        filters.addWidget(self.summary, 1)
        self.filter = QComboBox()
        self.filter.addItem("Todos los resultados", None)
        for estado, (label, _) in ESTADOS.items():
            self.filter.addItem(label, estado)
        self.filter.currentIndexChanged.connect(self._filter_rows)
        filters.addWidget(self.filter)
        layout.addLayout(filters)

        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels([
            "Resultado", "Tipo / serie / número", "Contraparte", "Emisión",
            "IGV SUNAT", "IGV local", "Total SUNAT", "Total local",
        ])
        self.table.verticalHeader().hide()
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemDoubleClicked.connect(self._detalle)
        layout.addWidget(self.table, 1)

        pages = QHBoxLayout()
        self.detail_button = QPushButton("Ver detalle")
        self.detail_button.clicked.connect(self._detalle)
        self.table.itemSelectionChanged.connect(self._buttons)
        pages.addWidget(self.detail_button)
        pages.addStretch()
        self.previous = QPushButton("Anterior")
        self.previous.clicked.connect(lambda: self._change_page(-1))
        pages.addWidget(self.previous)
        self.page_label = QLabel("0 registros")
        pages.addWidget(self.page_label)
        self.next = QPushButton("Siguiente")
        self.next.clicked.connect(lambda: self._change_page(1))
        pages.addWidget(self.next)
        layout.addLayout(pages)

        self.scope = QLabel("La comparación usa los campos disponibles en MySQL; no certifica la validez tributaria del comprobante.")
        self.scope.setWordWrap(True)
        self.scope.setTextFormat(Qt.TextFormat.PlainText)
        self.scope.setObjectName("muted")
        layout.addWidget(self.scope)
        decision_row = QHBoxLayout()
        decision_row.addWidget(QLabel("Decisión de trabajo:"))
        self.decision = QComboBox()
        self.decision.addItem("Selecciona una decisión", None)
        self.decision.addItem("Aceptar propuesta", "ACEPTAR")
        self.decision.addItem("Complementar propuesta", "COMPLEMENTAR")
        self.decision.addItem("Reemplazar propuesta", "REEMPLAZAR")
        self.decision.currentIndexChanged.connect(self._decision_changed)
        decision_row.addWidget(self.decision, 1)
        self.save_button = QPushButton("Guardar borrador local")
        self.save_button.clicked.connect(self._save)
        decision_row.addWidget(self.save_button)
        self.close_button = QPushButton("Cerrar")
        self.close_button.clicked.connect(self.reject)
        decision_row.addWidget(self.close_button)
        layout.addLayout(decision_row)
        self.decision_message = QLabel("Sin envío ni cambios en MySQL o SUNAT.")
        self.decision_message.setWordWrap(True)
        self.decision_message.setObjectName("muted")
        layout.addWidget(self.decision_message)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self._buttons()

    def _ticket_edited(self, *_):
        if self._comparison is not None:
            self._clear()
            self.message.setText("El ticket cambió. Consulta el ticket para actualizar la comparación.")
        self._buttons()

    def reject(self):
        if not self._busy:
            super().reject()

    def closeEvent(self, event):
        if self._busy:
            event.ignore()
        else:
            super().closeEvent(event)

    def _buttons(self, *_):
        ready = self._comparison is not None and not self._busy
        self.request_button.setEnabled(not self._busy)
        self.ticket.setEnabled(not self._busy)
        self.check_button.setEnabled(not self._busy and self.ticket.text().strip().isdigit())
        self.file_button.setEnabled(not self._busy)
        self.filter.setEnabled(ready)
        self.decision.setEnabled(ready)
        self.save_button.setEnabled(ready and bool(self.decision.currentData()))
        self.detail_button.setEnabled(ready and self.table.currentRow() >= 0 and self.table.rowCount() > 0)
        self.close_button.setEnabled(not self._busy)
        self.previous.setEnabled(ready and self._page > 0)
        self.next.setEnabled(ready and (self._page + 1) * POR_PAGINA < len(self._filtered))

    def _clear(self):
        self._comparison = None
        self._source = ""
        self._filtered = []
        self._page = 0
        self.table.setRowCount(0)
        self.filter.setCurrentIndex(0)
        self.decision.setCurrentIndex(0)
        self.summary.setText("Sin comparación")
        self.page_label.setText("0 registros")
        self.scope.setText("La comparación usa campos disponibles en MySQL; no certifica validez tributaria.")
        self._buttons()

    def _start(self, fn, args, callback, message):
        if self._busy:
            return
        self._clear()
        self._busy = True
        self.message.setText(message)
        self._buttons()
        self._task = _Task(fn, args)
        self._task.signals.result.connect(callback)
        self._task.signals.error.connect(self._error)
        QThreadPool.globalInstance().start(self._task)

    def _finish(self):
        self._task = None
        self._busy = False
        self._buttons()

    def _error(self, message):
        self._finish()
        self.message.setText(f"No se pudo completar: {message}")

    def _request_ticket(self):
        self.ticket.clear()
        self._start(self.api.solicitar_propuesta_sire, (self.empresa_id, self.libro, self.periodo),
                    self._ticket_created, "Solicitando la descarga de propuesta a SUNAT...")

    def _ticket_created(self, result):
        self._finish()
        if isinstance(result, dict) and result.get("listo") is True:
            self._show_comparison(result.get("comparacion"), "SUNAT informó que no existen documentos")
            return
        ticket = str(result.get("ticket", "")) if isinstance(result, dict) else ""
        if not ticket.isdigit():
            self.message.setText("SUNAT no devolvió un ticket reconocible.")
            return
        self.ticket.setText(ticket)
        self.message.setText(f"Ticket {ticket} generado. Pulsa Consultar ticket y comparar para verificar si terminó.")

    def _consult_ticket(self):
        ticket = self.ticket.text().strip()
        self._start(self.api.consultar_propuesta_sire, (self.empresa_id, self.libro, self.periodo, ticket),
                    self._ticket_result, "Consultando ticket y descargando la propuesta si está lista...")

    def _ticket_result(self, result):
        self._finish()
        if not isinstance(result, dict):
            self.message.setText("Respuesta de ticket no reconocida.")
            return
        if result.get("listo") is not True:
            self.message.setText(f"Ticket {result.get('ticket', '')}: {result.get('estado', 'sin estado')}. "
                                 "Puedes consultar nuevamente sin generar otro ticket.")
            return
        self._show_comparison(result.get("comparacion"), f"Ticket SUNAT {result.get('ticket', '')}")

    def _open_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Abrir propuesta SUNAT", "", "Propuesta SUNAT (*.txt *.zip)")
        if not path:
            return
        try:
            with open(path, "rb") as file:
                data = file.read(20 * 1024 * 1024 + 1)
            if len(data) > 20 * 1024 * 1024:
                raise ValueError("El archivo supera 20 MB.")
        except (OSError, ValueError) as exc:
            self.message.setText(str(exc))
            return
        self.ticket.clear()
        self._filename = Path(path).name
        self._start(self.api.comparar_propuesta_archivo,
                    (self.empresa_id, self.libro, self.periodo, Path(path).name, data),
                    self._file_result,
                    "Leyendo el archivo y comparando con MySQL...")

    def _file_result(self, result):
        self._finish()
        self._show_comparison(result, f"Archivo seleccionado: {self._filename}")

    def _show_comparison(self, result, source):
        if (not isinstance(result, dict) or not isinstance(result.get("filas"), list)
                or result.get("empresa_id") != self.empresa_id
                or result.get("libro") != self.libro or result.get("periodo") != self.periodo):
            self.message.setText("La API devolvió una comparación que no corresponde a esta sesión.")
            return
        self._comparison, self._source = result, source
        self.message.setText(f"{source} · RUC {result['ruc']}. Comparación completada. Doble clic sobre una fila para ver sus datos.")
        conteos = result["conteos"]
        self.summary.setText(" · ".join(f"{ESTADOS[k][0]}: {conteos.get(k, 0)}" for k in ESTADOS))
        self.scope.setText(result["criterio_local"] + " Coincide solo en identidad, fecha, moneda, base, IGV y total. Verifica que el ticket/archivo no tenga filtros.")
        self._filter_rows()

    def _filter_rows(self, *_):
        if not self._comparison:
            return
        estado = self.filter.currentData()
        self._filtered = [f for f in self._comparison["filas"] if not estado or f["estado"] == estado]
        self._page = 0
        self._render()

    def _change_page(self, delta):
        self._page += delta
        self._render()

    def _render(self):
        start = self._page * POR_PAGINA
        rows = self._filtered[start:start + POR_PAGINA]
        self.table.clearContents()
        self.table.setRowCount(len(rows))
        for i, fila in enumerate(rows):
            s, l = fila["sunat"], fila["local"]
            item = (s or l)[0]
            def value(docs, field):
                if len(docs) > 1:
                    return f"{len(docs)} documentos"
                if not docs:
                    return "—"
                v = docs[0].get(field)
                return f"{v} ({docs[0]['moneda'] or '?'})" if field == "total" and v is not None else str(v if v is not None else "—")
            label, color = ESTADOS[fila["estado"]]
            vals = [label, f"{item['tipo']} / {item['serie']}-{item['numero']}", item["contraparte"],
                    item["fecha_emision"], value(s, "igv"), value(l, "igv"), value(s, "total"), value(l, "total")]
            for j, val in enumerate(vals):
                cell = QTableWidgetItem(str(val))
                cell.setToolTip(str(val))
                if j == 0:
                    cell.setForeground(QColor(color))
                    cell.setToolTip("\n".join(fila["motivos"]) or label)
                self.table.setItem(i, j, cell)
        self.page_label.setText(f"{start + 1 if rows else 0}–{start + len(rows)} de {len(self._filtered)}")
        self._buttons()

    def _detalle(self, *_):
        row = self.table.currentRow()
        if row < 0 or row >= self.table.rowCount():
            return
        fila = self._filtered[self._page * POR_PAGINA + row]
        popup = QDialog(self)
        popup.setWindowTitle(ESTADOS[fila["estado"]][0])
        popup.resize(960, 550)
        layout = QVBoxLayout(popup)
        motivos = QLabel("\n".join(fila["motivos"]) or "Coincide en los campos comparados.")
        motivos.setWordWrap(True)
        motivos.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(motivos)
        cols = QHBoxLayout()
        for name, docs in (("SUNAT", fila["sunat"]), ("Syscontable", fila["local"])):
            panel = QVBoxLayout()
            panel.addWidget(QLabel(name))
            editor = QPlainTextEdit()
            editor.setReadOnly(True)
            editor.setPlainText("\n\n".join("\n".join(f"{k.replace('_', ' ').capitalize()}: {v}" for k, v in d.items()
                                                       if k != "campos_txt") for d in docs) or "Sin registro")
            panel.addWidget(editor)
            cols.addLayout(panel, 1)
        layout.addLayout(cols, 1)
        close = QPushButton("Cerrar")
        close.clicked.connect(popup.accept)
        layout.addWidget(close)
        popup.exec()

    def _decision_changed(self, *_):
        decision = self.decision.currentData()
        if decision and self._comparison:
            plan = generar_borrador(self._comparison, decision, self._source)
            self.decision_message.setText(
                f"{DECISIONES[decision]} "
                f"SUNAT a conservar: {len(plan['conservar_sunat'])}; candidatos locales: {len(plan['candidatos_locales'])}. "
                "Solo borrador, sin envío a SUNAT.")
        else:
            self.decision_message.setText("Sin envío ni cambios en MySQL o SUNAT.")
        self._buttons()

    def _save(self):
        if self._comparison is None or not self.decision.currentData():
            return
        decision = self.decision.currentData()
        result = generar_borrador(self._comparison, decision, self._source)
        answer = QMessageBox.question(self, "Confirmar borrador local",
            self.decision_message.text() + "\n\nRevisa las diferencias y la asignación al período antes de cualquier envío. "
            "¿Guardar la decisión como archivo JSON de revisión?", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Guardar borrador no enviado",
            f"SIRE_{self.libro.upper()}_{self._comparison['ruc']}_{self.periodo}_{decision}_BORRADOR.json", "JSON (*.json)")
        if not path:
            return
        try:
            Path(path).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "Borrador local", f"No se pudo guardar: {exc}")
            return
        self.message.setText("Borrador guardado localmente. No se envió ninguna decisión a SUNAT.")

class SireRegistroDialog(QDialog):
    """La descarga del libro presentado es independiente de la propuesta."""

    def __init__(self, api, empresa_id, libro, periodo, parent=None):
        super().__init__(parent)
        self.api, self.empresa_id, self.libro, self.periodo = api, empresa_id, libro, periodo
        self._busy = False
        self._task = None
        self._archivo = None
        self.setWindowTitle(f"Registro presentado {libro.upper()} · {periodo}")
        self.resize(780, 270)
        layout = QVBoxLayout(self)
        title = QLabel(f"Registro presentado {libro.upper()} · {periodo[:4]} / {periodo[4:]}")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        note = QLabel("SUNAT informa que este período ya está presentado. No corresponde preparar una nueva decisión de aceptación, complemento o reemplazo de la propuesta.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.message = QLabel("Solicita el archivo del registro presentado. La consulta no modifica SUNAT ni MySQL."
                              if libro == "rvie" else
                              "Por ahora, descarga el registro RCE presentado desde el portal SIRE. "
                              "La consulta automática del registro RCE necesita validar el servicio de descarga; no se utilizará el endpoint de propuesta.")
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        if libro == "rvie":
            controls = QHBoxLayout()
            self.request_button = QPushButton("Solicitar registro RVIE")
            self.request_button.setObjectName("primary")
            self.request_button.clicked.connect(self._request_ticket)
            controls.addWidget(self.request_button)
            self.ticket = QLineEdit()
            self.ticket.setPlaceholderText("Ticket del registro")
            self.ticket.setMaxLength(20)
            self.ticket.textChanged.connect(self._ticket_edited)
            controls.addWidget(self.ticket, 1)
            self.check_button = QPushButton("Consultar ticket")
            self.check_button.clicked.connect(self._consult_ticket)
            controls.addWidget(self.check_button)
            self.save_button = QPushButton("Guardar ZIP")
            self.save_button.clicked.connect(self._save)
            controls.addWidget(self.save_button)
            layout.addLayout(controls)
        layout.addWidget(self.message)
        layout.addStretch()
        self.close_button = QPushButton("Cerrar")
        self.close_button.clicked.connect(self.reject)
        layout.addWidget(self.close_button)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self._buttons()

    def _buttons(self, *_):
        self.close_button.setEnabled(not self._busy)
        if self.libro != "rvie":
            return
        self.request_button.setEnabled(not self._busy)
        self.ticket.setEnabled(not self._busy)
        self.check_button.setEnabled(not self._busy and self.ticket.text().strip().isascii()
                                     and self.ticket.text().strip().isdigit()
                                     and 10 <= len(self.ticket.text().strip()) <= 20)
        self.save_button.setEnabled(not self._busy and self._archivo is not None)

    def _ticket_edited(self, *_):
        self._archivo = None
        self._buttons()

    def reject(self):
        if not self._busy:
            super().reject()

    def closeEvent(self, event):
        if self._busy:
            event.ignore()
        else:
            super().closeEvent(event)

    def _start(self, fn, args, callback, message):
        if self._busy:
            return
        self._archivo = None
        self._busy = True
        self.message.setText(message)
        self._buttons()
        self._task = _Task(fn, args)
        self._task.signals.result.connect(callback)
        self._task.signals.error.connect(self._error)
        QThreadPool.globalInstance().start(self._task)

    def _finish(self):
        self._task = None
        self._busy = False
        self._buttons()

    def _error(self, message):
        self._finish()
        self.message.setText(f"No se pudo completar la descarga del registro: {message}")

    def _request_ticket(self):
        self.ticket.clear()
        self._start(self.api.solicitar_registro_rvie, (self.empresa_id, self.periodo),
                    self._ticket_created, "Solicitando el registro presentado a SUNAT...")

    def _ticket_created(self, result):
        self._finish()
        ticket = str(result.get("ticket", "")) if isinstance(result, dict) else ""
        if not (ticket.isascii() and ticket.isdigit() and 10 <= len(ticket) <= 20):
            self.message.setText("SUNAT no devolvió un ticket reconocible.")
            return
        self.ticket.setText(ticket)
        self.message.setText(f"Ticket {ticket} generado. Pulsa Consultar ticket para verificar si está listo.")

    def _consult_ticket(self):
        self._start(self.api.consultar_registro_rvie, (self.empresa_id, self.periodo, self.ticket.text().strip()),
                    self._ticket_result, "Consultando ticket del registro presentado...")

    def _ticket_result(self, result):
        self._finish()
        if not isinstance(result, dict) or result.get("ticket") != self.ticket.text().strip():
            self.message.setText("Respuesta de ticket no reconocida.")
            return
        if result.get("listo") is not True:
            self.message.setText(f"Ticket {result['ticket']}: {result.get('estado', 'sin estado')}. Consulta nuevamente sin generar otro ticket.")
            return
        if result.get("empresa_id") != self.empresa_id or result.get("periodo") != self.periodo:
            self.message.setText("El archivo no corresponde a la empresa o al período seleccionado.")
            return
        try:
            data = b64decode(result["archivo_b64"], validate=True)
            if not is_zipfile(BytesIO(data)):
                raise ValueError("ZIP no válido")
        except (KeyError, ValueError, TypeError):
            self.message.setText("SUNAT no devolvió un archivo ZIP reconocible.")
            return
        self._archivo = data
        self.message.setText("Registro listo. Guarda el ZIP en tu equipo. "
                             "No se ha interpretado como propuesta ni se ha comparado con MySQL.")
        self._buttons()

    def _save(self):
        if self._archivo is None or self._busy:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Guardar registro RVIE presentado",
            f"RVIE_{self.periodo}_{self.ticket.text().strip()}.zip", "ZIP (*.zip)")
        if not path:
            return
        try:
            Path(path).write_bytes(self._archivo)
        except OSError as exc:
            QMessageBox.warning(self, "Descarga del registro", f"No se pudo guardar: {exc}")
            return
        self.message.setText("ZIP guardado en tu equipo. Sin cambios en SUNAT ni MySQL.")
