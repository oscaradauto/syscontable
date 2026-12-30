"""Vista de los comprobantes recuperados de SUNAT y exportación local."""
from io import BytesIO
from pathlib import Path
from zipfile import is_zipfile

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, Signal, Slot
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QFileDialog, QHBoxLayout,
                               QLabel, QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from desktop.app.services.sire_descarga import (CAMPOS, ENCABEZADOS, guardar_excel, guardar_txts,
                                                resumen_totales)

POR_PAGINA = 150


class _ExportSignals(QObject):
    terminado = Signal(str)


class _ExportTask(QRunnable):
    def __init__(self, path, consulta):
        super().__init__()
        self.path, self.consulta = path, consulta
        self.signals = _ExportSignals()

    def run(self):
        try:
            guardar_excel(self.path, self.consulta)
        except (OSError, ValueError) as exc:
            self.signals.terminado.emit(str(exc))
        except Exception:
            self.signals.terminado.emit("No fue posible generar el Excel.")
        else:
            self.signals.terminado.emit("")


class SireConsultaDialog(QDialog):
    def __init__(self, consulta, parent=None, *, mostrar_zip=True):
        super().__init__(parent)
        self.consulta = consulta
        self._task = None
        self._page = 0
        self.setWindowTitle(f"{consulta.libro.upper()} · {consulta.periodo} · {consulta.origen}")
        self.resize(1250, 660)
        self.setMinimumSize(760, 480)
        layout = QVBoxLayout(self)
        title = QLabel(f"{consulta.libro.upper()} · {consulta.periodo[:4]}/{consulta.periodo[4:]} · {consulta.origen}")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        info = QLabel(f"RUC: {consulta.ruc or 'no informado'} · Ticket: {consulta.ticket or 'archivo local'}")
        info.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(info)
        self.summary = QLabel()
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self._resumen()
        self.selector = QComboBox()
        if consulta.documentos is not None:
            self.selector.addItem("Comprobantes interpretados", -1)
        for i, archivo in enumerate(consulta.archivos):
            self.selector.addItem(f"TXT original · {archivo.nombre}", i)
        self.selector.currentIndexChanged.connect(self._cambiar_vista)
        self.selector.setVisible(self.selector.count() > 1)
        layout.addWidget(self.selector)
        self.table = QTableWidget()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.itemDoubleClicked.connect(self._detalle)
        layout.addWidget(self.table, 1)
        pages = QHBoxLayout()
        pages.addStretch()
        self.previous = QPushButton("Anterior")
        self.previous.clicked.connect(lambda: self._cambiar_pagina(-1))
        pages.addWidget(self.previous)
        self.page_label = QLabel()
        pages.addWidget(self.page_label)
        self.next = QPushButton("Siguiente")
        self.next.clicked.connect(lambda: self._cambiar_pagina(1))
        pages.addWidget(self.next)
        layout.addLayout(pages)
        self.message = QLabel("Doble clic sobre una fila para ver todos sus campos.")
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        controls = QHBoxLayout()
        self.txt_button = QPushButton("Guardar TXT original" if len(consulta.archivos) <= 1 else "Guardar TXT originales")
        self.txt_button.clicked.connect(self._guardar_txt)
        self.txt_button.setVisible(bool(consulta.archivos))
        controls.addWidget(self.txt_button)
        self.zip_button = QPushButton("Guardar ZIP original")
        self.zip_button.clicked.connect(self._guardar_zip)
        self.zip_button.setVisible(bool(mostrar_zip and consulta.paquete and is_zipfile(BytesIO(consulta.paquete))))
        controls.addWidget(self.zip_button)
        self.excel_button = QPushButton("Exportar Excel")
        self.excel_button.setObjectName("primary")
        self.excel_button.clicked.connect(self._excel)
        controls.addWidget(self.excel_button)
        controls.addStretch()
        self.close_button = QPushButton("Cerrar")
        self.close_button.clicked.connect(self.reject)
        controls.addWidget(self.close_button)
        layout.addLayout(controls)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self._render()

    def _resumen(self):
        c = self.consulta
        texto = [c.aviso] if c.aviso else []
        if c.documentos is not None:
            observados = sum(bool(d["observaciones"]) for d in c.documentos)
            texto.append(f"{len(c.documentos)} comprobantes · {observados} con observaciones de revisión.")
            for moneda, g in resumen_totales(c):
                def importe(i):
                    return f"{g[i]:,.2f}" if g[i+3] < g[0] else "no informado"
                texto.append(f"{moneda}: {g[0]} · Base {importe(1)} · IGV {importe(2)} · Total {importe(3)}"
                             + (f" · Sin base/IGV/total: {g[4]}/{g[5]}/{g[6]}" if any(g[4:]) else ""))
            texto.append("Importes del archivo, sin conversión. Cuenta contable: completar en Excel; no se guarda en MySQL.")
        self.summary.setText("\n".join(texto))

    def _cambiar_vista(self, *_):
        self._page = 0
        self._render()

    def _cambiar_pagina(self, delta):
        self._page = max(0, self._page + delta)
        self._render()

    def _vista(self):
        indice = self.selector.currentData()
        if indice == -1:
            return ENCABEZADOS, self.consulta.documentos, True
        archivo = self.consulta.archivos[indice]
        n = max((len(f) for f in archivo.filas), default=1)
        return tuple(f"Campo {i}" for i in range(1, n+1)), archivo.filas, False

    def _render(self):
        # El selector puede emitir señales durante la construcción. La vista se
        # actualiza solo después de crear todos los controles.
        if not hasattr(self, "table") or not hasattr(self, "page_label"):
            return
        headers, filas, normalizado = self._vista()
        inicio = self._page * POR_PAGINA
        pagina = filas[inicio:inicio+POR_PAGINA]
        self.table.clear()
        self.table.setColumnCount(len(headers))
        self.table.setHorizontalHeaderLabels(list(headers))
        self.table.setRowCount(len(pagina))
        for j, fila in enumerate(pagina):
            valores = ((" | ".join(fila[k]) if k == "observaciones" else fila.get(k)) for k in CAMPOS) if normalizado else fila
            for i, valor in enumerate(valores):
                item = QTableWidgetItem("" if valor is None else str(valor))
                self.table.setItem(j, i, item)
        if normalizado:
            for j, width in enumerate((205, 120, 70, 80, 100, 100, 80, 145, 260, 90, 125, 110, 145, 145, 360)):
                self.table.setColumnWidth(j, width)
        else:
            for j in range(len(headers)):
                self.table.setColumnWidth(j, 135)
        self.page_label.setText(f"{inicio+1}–{inicio+len(pagina)} de {len(filas)}" if filas else "0 filas")
        self.previous.setVisible(len(filas) > POR_PAGINA)
        self.next.setVisible(len(filas) > POR_PAGINA)
        self.previous.setEnabled(self._page > 0)
        self.next.setEnabled(inicio + POR_PAGINA < len(filas))

    def _detalle(self, item):
        headers, filas, normalizado = self._vista()
        fila = filas[self._page * POR_PAGINA + item.row()]
        valores = [(" | ".join(fila[k]) if k == "observaciones" else fila.get(k)) for k in CAMPOS] if normalizado else fila
        dialog = QDialog(self)
        dialog.setWindowTitle("Detalle de comprobante" if normalizado else "Detalle de fila TXT")
        dialog.resize(740, 580)
        layout = QVBoxLayout(dialog)
        detalle = QPlainTextEdit()
        detalle.setReadOnly(True)
        detalle.setPlainText("\n".join(f"{k}: {v if v is not None and v != '' else '—'}" for k, v in zip(headers, valores)))
        layout.addWidget(detalle)
        cerrar = QPushButton("Cerrar")
        cerrar.clicked.connect(dialog.accept)
        layout.addWidget(cerrar)
        dialog.exec()

    def _nombre(self):
        c = self.consulta
        return f"{c.libro.upper()}_{c.periodo}_{'presentado' if c.origen == 'REGISTRO PRESENTADO' else 'propuesta'}"

    def _guardar_txt(self):
        if self._task or not self.consulta.archivos:
            return
        try:
            if len(self.consulta.archivos) == 1:
                archivo = self.consulta.archivos[0]
                path, _ = QFileDialog.getSaveFileName(self, "Guardar TXT original", archivo.nombre, "TXT (*.txt)")
                if not path:
                    return
                Path(path).write_bytes(archivo.contenido)
            else:
                folder = QFileDialog.getExistingDirectory(self, "Guardar todos los TXT originales en una carpeta")
                if not folder:
                    return
                guardar_txts(folder, self.consulta.archivos)
            self.message.setText("TXT guardado(s) sin modificar los bytes originales.")
        except (OSError, ValueError) as exc:
            self.message.setText(f"No se guardó el TXT: {exc}")

    def _guardar_zip(self):
        if self._task or not self.consulta.paquete or not is_zipfile(BytesIO(self.consulta.paquete)):
            return
        path, _ = QFileDialog.getSaveFileName(self, "Guardar descarga ZIP", self._nombre()+".zip", "ZIP (*.zip)")
        if path:
            try:
                Path(path).write_bytes(self.consulta.paquete)
                self.message.setText("ZIP guardado. Si la descarga contenía varias partes, se conservaron dentro de un ZIP agrupador.")
            except OSError:
                self.message.setText("No se pudo guardar el ZIP.")

    def _excel(self):
        if self._task:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Exportar consulta SIRE", self._nombre()+".xlsx", "Excel (*.xlsx)")
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        self._task = _ExportTask(path, self.consulta)
        self._task.signals.terminado.connect(self._excel_terminado)
        self.message.setText("Generando Excel de todos los comprobantes, no solo de la página visible...")
        for button in (self.txt_button, self.zip_button, self.excel_button, self.close_button):
            button.setEnabled(False)
        QThreadPool.globalInstance().start(self._task)

    @Slot(str)
    def _excel_terminado(self, error):
        self._task = None
        self.message.setText(f"No se pudo exportar: {error}" if error else "Excel guardado. No se modificaron MySQL ni SUNAT.")
        for button in (self.txt_button, self.zip_button, self.excel_button, self.close_button):
            button.setEnabled(True)

    def reject(self):
        if not self._task:
            super().reject()

    def closeEvent(self, event):
        if self._task:
            event.ignore()
        else:
            super().closeEvent(event)
