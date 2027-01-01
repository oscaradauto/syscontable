"""Selector de comprobantes de SIRE dedicado a consulta CPE."""
from html import escape

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QHeaderView,
)
from desktop.app.services.cpe_batch import analizar_carga_sire, MAX_DOCUMENTOS
from desktop.app.ui.theme import REVIEW_BG, REVIEW_TEXT

PAGE = 100


class SireCpeDialog(QDialog):
    """Selección persistente por fila de origen, independiente del filtro y página."""

    def __init__(self, consulta, parent, seleccionar_cpe):
        super().__init__(parent)
        self.consulta = consulta
        self.seleccionar_cpe = seleccionar_cpe
        self.documentos = consulta.documentos or []
        try:
            self.aptos, self.omitidos = analizar_carga_sire(consulta)
            error = ""
        except ValueError as exc:
            self.aptos = {}
            error = str(exc)
            self.omitidos = {i: error for i in range(len(self.documentos))}
        self.seleccion = set(self.aptos)
        self._page = 0
        self._filas = []
        self.setWindowTitle("Traer comprobantes desde SIRE")
        self.resize(1320, 740)
        self.setMinimumSize(760, 500)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)
        libro = "Compras · RCE" if consulta.libro == "rce" else "Ventas · RVIE"
        title = QLabel("Seleccionar comprobantes para consulta CPE")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        subtitle = QLabel(f"{libro} · {consulta.periodo[:4]}/{consulta.periodo[4:]} · {consulta.origen}")
        subtitle.setTextFormat(Qt.TextFormat.PlainText)
        subtitle.setObjectName("subtitle")
        layout.addWidget(subtitle)
        self.resumen = QLabel()
        self.resumen.setWordWrap(True)
        self.resumen.setObjectName("summary")
        layout.addWidget(self.resumen)
        nota = QLabel(error or ("No se reconocieron comprobantes en esta descarga." if not self.documentos else
            "Todos los comprobantes aptos están seleccionados. "
            "Las filas en ámbar requieren revisión y se omiten de la consulta. "
            "La carga no inicia consultas ni modifica SUNAT."))
        nota.setTextFormat(Qt.TextFormat.PlainText)
        nota.setWordWrap(True)
        nota.setObjectName("muted")
        layout.addWidget(nota)
        acciones = QHBoxLayout()
        self.buscar = QLineEdit()
        self.buscar.setPlaceholderText("Buscar RUC, proveedor, cliente o comprobante")
        acciones.addWidget(self.buscar, 1)
        self.filtro = QComboBox()
        self.filtro.addItem("Todos los comprobantes", "todos")
        self.filtro.addItem("Aptos para consulta", "aptos")
        self.filtro.addItem("Omitidos / revisar", "omitidos")
        acciones.addWidget(self.filtro)
        self.todos = QPushButton("Seleccionar todos los aptos")
        self.todos.clicked.connect(self._seleccionar_todos)
        acciones.addWidget(self.todos)
        self.ninguno = QPushButton("Desmarcar todos")
        self.ninguno.clicked.connect(self._desmarcar)
        acciones.addWidget(self.ninguno)
        layout.addLayout(acciones)
        self.table = QTableWidget(0, 9)
        self.table.setHorizontalHeaderLabels(["Incluir", "RUC emisor", "Comprobante",
            "Emisión", "Proveedor / cliente", "Moneda", "Total", "Estado", "Motivo"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        for col, ancho in enumerate((75, 115, 125, 105, 225, 80, 115, 105, 270)):
            self.table.setColumnWidth(col, ancho)
        self.table.horizontalHeader().setSectionResizeMode(8, QHeaderView.ResizeMode.Stretch)
        self.table.itemChanged.connect(self._marcar)
        layout.addWidget(self.table, 1)
        nav = QHBoxLayout()
        self.seleccionar_pagina = QPushButton("Seleccionar aptos de esta página")
        self.seleccionar_pagina.clicked.connect(self._seleccionar_pagina)
        nav.addWidget(self.seleccionar_pagina)
        nav.addStretch()
        self.anterior = QPushButton("Anterior")
        self.anterior.clicked.connect(lambda: self._navegar(-1))
        self.pagina = QLabel()
        self.siguiente = QPushButton("Siguiente")
        self.siguiente.clicked.connect(lambda: self._navegar(1))
        for w in (self.anterior, self.pagina, self.siguiente):
            nav.addWidget(w)
        layout.addLayout(nav)
        pie = QHBoxLayout()
        self.cargar = QPushButton()
        self.cargar.setObjectName("primary")
        self.cargar.clicked.connect(self._cargar)
        pie.addWidget(self.cargar, 1)
        cerrar = QPushButton("Volver")
        cerrar.clicked.connect(self.reject)
        pie.addWidget(cerrar)
        layout.addLayout(pie)
        for w in self.findChildren(QPushButton):
            w.setAutoDefault(False)
        self.buscar.textChanged.connect(self._filtrar)
        self.filtro.currentIndexChanged.connect(self._filtrar)
        self._filtrar()

    def _filtrar(self, *_):
        q = self.buscar.text().strip().casefold()
        estado = self.filtro.currentData()
        self._filas = []
        for i, d in enumerate(self.documentos):
            if estado == "aptos" and i not in self.aptos or estado == "omitidos" and i not in self.omitidos:
                continue
            emisor = self.consulta.ruc if self.consulta.libro == "rvie" else d.get("contraparte")
            texto = f'{emisor or ""} {d.get("contraparte") or ""} {d.get("razon_social") or ""} {d.get("serie") or ""}-{d.get("numero") or ""}'.casefold()
            if q and q not in texto:
                continue
            self._filas.append(i)
        self._page = 0
        self._render()

    def _visible(self):
        return self._filas[self._page*PAGE:(self._page+1)*PAGE]

    def _render(self):
        self.table.blockSignals(True)
        self.table.setUpdatesEnabled(False)
        try:
            visibles = self._visible()
            self.table.setRowCount(len(visibles))
            for row, i in enumerate(visibles):
                d = self.documentos[i]
                apto = i in self.aptos
                dato = self.aptos.get(i, {})
                check = QTableWidgetItem()
                check.setData(Qt.ItemDataRole.UserRole, i)
                check.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable |
                               Qt.ItemFlag.ItemIsUserCheckable if apto else Qt.ItemFlag.NoItemFlags)
                check.setCheckState(Qt.CheckState.Checked if i in self.seleccion else Qt.CheckState.Unchecked)
                if not apto:
                    check.setBackground(QColor(REVIEW_BG))
                    check.setToolTip("Requiere revisión; no se enviará a CPE.")
                self.table.setItem(row, 0, check)
                emisor = self.consulta.ruc if self.consulta.libro == "rvie" else d.get("contraparte")
                valores = (dato.get("numRuc", emisor),
                    f'{d.get("tipo") or ""} · {d.get("serie") or ""}-{d.get("numero") or ""}',
                    dato.get("fechaEmision", d.get("fecha_emision")), d.get("razon_social"),
                    d.get("moneda"), dato.get("monto", d.get("total")),
                    "Apto" if apto else "Omitido", self.omitidos.get(i, ""))
                for col, valor in enumerate(valores, 1):
                    texto = "" if valor is None else str(valor)
                    item = QTableWidgetItem(texto)
                    item.setToolTip("<qt>" + escape(texto) + "</qt>")
                    if not apto:
                        item.setBackground(QColor(REVIEW_BG))
                        item.setForeground(QColor(REVIEW_TEXT))
                    elif col == 7:
                        item.setForeground(QColor("#76e0b3"))
                    if col == 6:
                        item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    self.table.setItem(row, col, item)
        finally:
            self.table.setUpdatesEnabled(True)
            self.table.blockSignals(False)
        self._actualizar()

    def _actualizar(self):
        n = len(self.seleccion)
        lotes = (n+MAX_DOCUMENTOS-1)//MAX_DOCUMENTOS
        self.resumen.setText(f"{len(self.documentos)} encontrados   ·   {len(self.aptos)} aptos   ·   "
            f"{len(self.omitidos)} omitidos (revisar)   ·   {n} seleccionados   ·   {lotes} lotes automáticos")
        self.cargar.setText(f"Cargar {n} comprobante(s) en CPE")
        self.cargar.setEnabled(n > 0)
        self.todos.setEnabled(n < len(self.aptos))
        self.ninguno.setEnabled(n > 0)
        self.seleccionar_pagina.setEnabled(any(i in self.aptos and i not in self.seleccion for i in self._visible()))
        self.anterior.setEnabled(self._page > 0)
        self.siguiente.setEnabled((self._page+1)*PAGE < len(self._filas))
        self.pagina.setText(f"Página {self._page+1} de {max(1, (len(self._filas)+PAGE-1)//PAGE)} · {len(self._filas)} filas")

    def _marcar(self, item):
        if item.column() != 0:
            return
        i = item.data(Qt.ItemDataRole.UserRole)
        if i not in self.aptos:
            return
        if item.checkState() == Qt.CheckState.Checked:
            self.seleccion.add(i)
        else:
            self.seleccion.discard(i)
        self._actualizar()

    def _seleccionar_todos(self):
        self.seleccion = set(self.aptos)
        self._render()

    def _desmarcar(self):
        self.seleccion.clear()
        self._render()

    def _seleccionar_pagina(self):
        self.seleccion.update(i for i in self._visible() if i in self.aptos)
        self._render()

    def _navegar(self, delta):
        self._page += delta
        self._render()

    def _cargar(self):
        if self.seleccion and self.seleccionar_cpe(self.consulta, sorted(self.seleccion), self):
            self.accept()
