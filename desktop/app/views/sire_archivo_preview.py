"""Vista previa de las líneas exactas del archivo, sin modificar el contenido."""
from decimal import Decimal

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QLabel, QPlainTextEdit,
    QPushButton, QSpinBox, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)


# Solo etiquetas de posiciones que ya conoce el generador. Las demás
# conservan su posición numérica, incluso cuando son campos libres.
COMUN = {1: "RUC empresa", 2: "Razón social", 3: "Período", 4: "CAR", 5: "Emisión",
         6: "Fecha vencimiento/pago", 7: "Tipo comprobante", 8: "Serie"}
RVIE = {**COMUN, 9: "Número", 10: "Número final", 11: "Tipo documento cliente",
        12: "Documento cliente", 13: "Nombre cliente", 14: "Exportación", 15: "Base gravada",
        16: "Descuento base", 17: "IGV", 18: "Descuento IGV", 19: "Exonerado", 20: "Inafecto",
        21: "ISC", 26: "Importe total", 27: "Moneda", 28: "Tipo de cambio",
        29: "Fecha referencia", 30: "Tipo referencia", 31: "Serie referencia", 32: "Número referencia"}
RCE = {**COMUN, 9: "Año DUA/DSI", 10: "Número", 11: "Número final", 12: "Tipo documento proveedor",
       13: "Documento proveedor", 14: "Nombre proveedor", 15: "Base DG", 16: "IGV DG",
       17: "Base DGNG", 18: "IGV DGNG", 19: "Base DNG", 20: "IGV DNG",
       21: "Adquisiciones no gravadas", 22: "ISC", 25: "Importe total", 26: "Moneda",
       27: "Tipo de cambio", 28: "Fecha referencia", 29: "Tipo referencia", 30: "Serie referencia",
       32: "Número referencia", 33: "Clasificación bienes/servicios"}


class SireArchivoPreview(QDialog):
    def __init__(self, archivo, manifiesto, simulado=False, parent=None):
        super().__init__(parent)
        self.archivo = archivo
        rvie = manifiesto["anexo"] in (2, 3)
        self.etiquetas = RVIE if rvie else RCE
        total = sum((Decimal(ln.split("|")[25 if rvie else 24]) for ln in archivo.lineas), Decimal("0"))
        self.setWindowTitle("Vista previa TXT SIRE" + (" · SIMULACIÓN" if simulado else ""))
        self.resize(1050, 680)
        layout = QVBoxLayout(self)
        titulo = QLabel(archivo.nombre_txt)
        titulo.setStyleSheet("font-size: 16pt; font-weight: 650;")
        titulo.setWordWrap(True)
        layout.addWidget(titulo)
        info = QLabel(f"Anexo {manifiesto['anexo']} · {len(archivo.lineas)} registros · "
                      f"{archivo.campos} campos por registro · {len(archivo.txt_bytes):,} bytes · UTF-8 / CRLF")
        info.setWordWrap(True)
        layout.addWidget(info)
        totales = QLabel(f"Total de los registros del TXT: {total:,.2f} PEN"
                         + (f" · Registros exclusivos SUNAT excluidos: {manifiesto['omitidos_sunat']}"
                            if manifiesto["anexo"] in (3, 11) else ""))
        totales.setWordWrap(True)
        layout.addWidget(totales)
        aviso = QLabel("DATOS FICTICIOS · NO ENVIAR A SUNAT." if simulado else
                       "Contenido exacto del ZIP revisado. La estructura local no sustituye la validación tributaria.")
        aviso.setWordWrap(True)
        layout.addWidget(aviso)
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Registro:"))
        self.indice = QSpinBox()
        self.indice.setRange(1, len(archivo.lineas))
        self.indice.valueChanged.connect(self._render)
        controls.addWidget(self.indice)
        self.anterior = QPushButton("Anterior")
        self.siguiente = QPushButton("Siguiente")
        self.anterior.clicked.connect(lambda: self.indice.setValue(self.indice.value()-1))
        self.siguiente.clicked.connect(lambda: self.indice.setValue(self.indice.value()+1))
        controls.addWidget(self.anterior)
        controls.addWidget(self.siguiente)
        controls.addStretch()
        layout.addLayout(controls)
        splitter = QSplitter(Qt.Orientation.Vertical)
        campos = QWidget()
        group = QVBoxLayout(campos)
        group.setContentsMargins(0, 0, 0, 0)
        group.addWidget(QLabel("Campos del registro (posición en el anexo)"))
        self.table = QTableWidget(archivo.campos, 2)
        self.table.setHorizontalHeaderLabels(["Campo", "Contenido"])
        self.table.verticalHeader().hide()
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        group.addWidget(self.table)
        splitter.addWidget(campos)
        raw = QWidget()
        raw_layout = QVBoxLayout(raw)
        raw_layout.setContentsMargins(0, 0, 0, 0)
        raw_layout.addWidget(QLabel("Línea exacta (palote final; terminador CRLF en el archivo)"))
        self.linea = QPlainTextEdit()
        self.linea.setReadOnly(True)
        self.linea.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.linea.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        raw_layout.addWidget(self.linea)
        splitter.addWidget(raw)
        splitter.setStretchFactor(0, 4)
        splitter.setStretchFactor(1, 1)
        layout.addWidget(splitter, 1)
        buttons = QHBoxLayout()
        sha = QLabel("SHA-256 ZIP: " + manifiesto["sha256"])
        sha.setWordWrap(True)
        sha.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        buttons.addWidget(sha, 1)
        self.guardar = QPushButton("Guardar TXT")
        self.guardar.clicked.connect(lambda: self.done(2))
        buttons.addWidget(self.guardar)
        cerrar = QPushButton("Cerrar")
        cerrar.clicked.connect(self.accept)
        buttons.addWidget(cerrar)
        layout.addLayout(buttons)
        self._render(1)

    def _render(self, indice):
        linea = self.archivo.lineas[indice-1]
        self.linea.setPlainText(linea)
        for i, valor in enumerate(linea[:-1].split("|")):
            self.table.setItem(i, 0, QTableWidgetItem(f"{i+1:02d} · {self.etiquetas.get(i+1, 'Campo')}"))
            item = QTableWidgetItem(valor)
            item.setToolTip(valor if valor else "Campo vacío")
            self.table.setItem(i, 1, item)
        self.table.scrollToTop()
        self.anterior.setEnabled(indice > 1)
        self.siguiente.setEnabled(indice < len(self.archivo.lineas))
