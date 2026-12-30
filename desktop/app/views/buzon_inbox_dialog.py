"""Bandeja nativa temporal: solo muestra el listado observado del portal SOL."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QHeaderView, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from desktop.app.services.buzon_inbox import InboxError, parse_page


class BuzonInboxDialog(QDialog):
    def __init__(self, portal, ruc, parent=None):
        super().__init__(parent)
        self._portal = portal
        self._ruc = ruc
        self._page = 1
        self._pages = 0
        self._busy = False
        self._generation = 0
        self.setWindowTitle("Bandeja SUNAT · Consulta")
        self.resize(1020, 640)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        note = QLabel(
            "Consulta temporal de la sesión SOL del visor. Comprueba el RUC en el portal "
            "antes de continuar. Para abrir mensajes o descargar adjuntos, vuelve al "
            "visor oficial: abrir un detalle puede cambiar su estado de lectura."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        self.confirm = QCheckBox(f"Verifiqué en SUNAT que la sesión corresponde al RUC {ruc}")
        layout.addWidget(self.confirm)
        self.filters = QComboBox()
        self.filters.addItem("Notificaciones", 2)
        self.filters.addItem("Mensajes", 1)
        self.subject = QLineEdit()
        self.subject.setMaxLength(200)
        self.subject.setPlaceholderText("Buscar por asunto")
        self.search = QPushButton("Consultar")
        self.search.setObjectName("primary")
        row = QHBoxLayout()
        row.addWidget(self.filters)
        row.addWidget(self.subject, 1)
        row.addWidget(self.search)
        layout.addLayout(row)

        self.status = QLabel("Confirma la empresa para consultar.")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Asunto", "Fecha SUNAT", "Adjuntos", "Código"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setWordWrap(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for index in (1, 2, 3):
            header.setSectionResizeMode(index, QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table, 1)

        footer = QHBoxLayout()
        self.previous = QPushButton("Anterior")
        self.next = QPushButton("Siguiente")
        self.pagination = QLabel("Sin consulta")
        footer.addWidget(self.previous)
        footer.addWidget(self.pagination)
        footer.addWidget(self.next)
        footer.addStretch()
        close = QPushButton("Volver al visor SOL")
        footer.addWidget(close)
        layout.addLayout(footer)

        self.confirm.toggled.connect(self._reset)
        self.filters.currentIndexChanged.connect(self._reset)
        self.subject.textChanged.connect(self._reset)
        self.search.clicked.connect(lambda: self._query(1))
        self.subject.returnPressed.connect(lambda: self._query(1))
        self.previous.clicked.connect(lambda: self._query(self._page - 1))
        self.next.clicked.connect(lambda: self._query(self._page + 1))
        close.clicked.connect(self.reject)
        self._update_buttons()

    def _update_buttons(self):
        ready = self.confirm.isChecked() and not self._busy
        self.search.setEnabled(ready)
        self.previous.setEnabled(ready and self._pages > 0 and self._page > 1)
        self.next.setEnabled(ready and self._page < self._pages)
        self.filters.setEnabled(not self._busy)
        self.subject.setEnabled(not self._busy)

    def _clear(self):
        self.table.setRowCount(0)
        self.pagination.setText("Sin consulta")
        self._page, self._pages = 1, 0

    def _reset(self, *_):
        self._generation += 1
        self._portal.cancel_inbox()
        self._busy = False
        self._clear()
        self.status.setText(
            "Pulsa Consultar." if self.confirm.isChecked()
            else "Confirma la empresa para consultar."
        )
        self._update_buttons()

    def _query(self, page):
        if self._busy or not self.confirm.isChecked() or not 1 <= page <= max(1, self._pages):
            return
        self._generation += 1
        generation = self._generation
        self._busy = True
        self._clear()
        self.status.setText("Consultando el listado en SUNAT...")
        self._update_buttons()

        def completed(raw, error):
            if generation != self._generation:
                return
            self._busy = False
            if error is None:
                try:
                    result = parse_page(raw, page, self._ruc)
                except InboxError as exc:
                    error = str(exc)
            if error is not None:
                self.status.setText(error)
                self._update_buttons()
                return
            self._page, self._pages = page, result.pages
            self.table.setRowCount(len(result.rows))
            for index, entry in enumerate(result.rows):
                for column, value in enumerate(
                    (entry.asunto, entry.fecha, str(entry.adjuntos), entry.codigo)
                ):
                    self.table.setItem(index, column, QTableWidgetItem(value))
            self.table.resizeRowsToContents()
            self.pagination.setText(
                f"Página {page} de {max(1, result.pages)} · {result.records} registros"
            )
            self.status.setText("Listado consultado. No se abrió ningún detalle.")
            self._update_buttons()

        self._portal.request_inbox(
            self.filters.currentData(), page, self.subject.text(), completed
        )

    def done(self, result):
        self._generation += 1
        self._portal.cancel_inbox()
        self._clear()
        super().done(result)
