"""Previsualizar y guardar en MySQL; sin operaciones tributarias remotas."""
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, Signal, Slot
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QHBoxLayout, QLabel,
                               QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from desktop.app.services.sunat_api_client import SunatApiError
from desktop.app.ui.theme import STATUS_COLORS

PAGE = 150


class _Signals(QObject):
    resultado = Signal(object, str)


class _Task(QRunnable):
    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.signals = _Signals()

    def run(self):
        try:
            self.signals.resultado.emit(self.fn(), "")
        except SunatApiError as exc:
            self.signals.resultado.emit(None, str(exc))
        except Exception:
            self.signals.resultado.emit(None, "No se pudo completar la operación local.")


class SireImportDialog(QDialog):
    def __init__(self, consulta, api, empresa_id, parent=None, *, contabilizar=False, seleccion_previa=None):
        super().__init__(parent)
        self.consulta, self.api, self.empresa_id = consulta, api, empresa_id
        self.contabilizar = contabilizar
        self._seleccion_previa = set(seleccion_previa or ())
        self.comprobante_ids = set()
        self._existentes = set()
        self.filas, self.seleccion, self.huella = [], set(), None
        self.importados, self._page, self._task = 0, 0, None
        self.setWindowTitle("Seleccionar comprobantes para contabilizar" if contabilizar else
                            "Importar a " + ("ventas" if consulta.libro == "rvie" else "compras"))
        self.resize(1120, 650)
        layout = QVBoxLayout(self)
        title = QLabel(f"{consulta.libro.upper()} · {consulta.periodo} · RUC {consulta.ruc}")
        title.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(title)
        label = QLabel("Solo se agregarán comprobantes nuevos al registro local. No se modifican los existentes ni se envían registros a SUNAT.")
        label.setWordWrap(True)
        layout.addWidget(label)
        self.soles = QCheckBox("Confirmo que los importes de la descarga están expresados en soles (PEN).")
        self.soles.toggled.connect(self._moneda)
        layout.addWidget(self.soles)
        self.message = QLabel("Confirma la moneda de la descarga y previsualiza.")
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.preview = QPushButton("Previsualizar importación")
        self.preview.setObjectName("primary")
        self.preview.clicked.connect(self._preview)
        layout.addWidget(self.preview)
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(["Guardar", "Tipo / serie / número", "Contraparte", "Emisión",
                                              "Total", "Estado", "Motivo", "Fila"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.itemChanged.connect(self._marcar)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.setColumnWidth(1, 170)
        self.table.setColumnWidth(6, 360)
        layout.addWidget(self.table, 1)
        nav = QHBoxLayout()
        self.prev = QPushButton("Anterior")
        self.prev.clicked.connect(lambda: self._navegar(-1))
        self.next = QPushButton("Siguiente")
        self.next.clicked.connect(lambda: self._navegar(1))
        self.page = QLabel()
        self.all = QPushButton("Seleccionar aptos" if contabilizar else "Seleccionar nuevos")
        self.all.clicked.connect(lambda: self._seleccionar(True))
        self.none = QPushButton("Desmarcar")
        self.none.clicked.connect(lambda: self._seleccionar(False))
        for w in (self.all, self.none, self.prev, self.page, self.next):
            nav.addWidget(w)
        layout.addLayout(nav)
        actions = QHBoxLayout()
        self.save = QPushButton("Continuar a asientos" if contabilizar else "Guardar seleccionados en MySQL")
        self.save.setObjectName("primary")
        self.save.clicked.connect(self._save)
        self.close_button = QPushButton("Cerrar")
        self.close_button.clicked.connect(self.reject)
        actions.addWidget(self.save, 1)
        actions.addWidget(self.close_button)
        layout.addLayout(actions)
        for w in self.findChildren(QPushButton):
            w.setAutoDefault(False)
        self._render()
        if contabilizar:
            label.setText("Selecciona los comprobantes que deseas contabilizar. Solo se importarán los nuevos; "
                          "los que coinciden con MySQL se reutilizarán. Después podrás revisar y confirmar los asientos.")

    def _elegible(self, f):
        return f["estado"] == "NUEVO" or (self.contabilizar and f["estado"] == "YA_REGISTRADO"
                                           and type(f.get("comprobante_id")) is int)

    def _moneda(self, *_):
        self.huella, self.filas, self.seleccion, self._page = None, [], set(), 0
        self._render()

    def _render(self):
        self.table.blockSignals(True)
        rows = self.filas[self._page*PAGE:(self._page+1)*PAGE]
        self.table.setRowCount(len(rows))
        for i,f in enumerate(rows):
            check = QTableWidgetItem()
            check.setData(Qt.ItemDataRole.UserRole, f["fila"])
            check.setFlags((Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable) if self._elegible(f) else Qt.ItemFlag.NoItemFlags)
            check.setCheckState(Qt.CheckState.Checked if f["fila"] in self.seleccion else Qt.CheckState.Unchecked)
            self.table.setItem(i, 0, check)
            vals = (f'{f["tipo"]} / {f["serie"]}-{f["numero"]}', f["contraparte"], f["fecha"], f["total"],
                    f["estado"], f["detalle"], str(f["fila"]))
            for j,v in enumerate(vals, 1):
                it = QTableWidgetItem(str(v))
                it.setToolTip(str(v))
                if j == 5 and v in STATUS_COLORS:
                    it.setForeground(QColor(STATUS_COLORS[v]))
                    font = it.font()
                    font.setBold(True)
                    it.setFont(font)
                self.table.setItem(i,j,it)
        self.table.blockSignals(False)
        self._controls()

    def _controls(self):
        libre = self._task is None
        nuevos = sum(self._elegible(f) for f in self.filas)
        self.page.setText(f"{len(self.seleccion)} seleccionados · Página {self._page+1}/{max(1,(len(self.filas)+PAGE-1)//PAGE)}")
        self.soles.setEnabled(libre)
        self.preview.setEnabled(libre and self.soles.isChecked())
        self.table.setEnabled(libre)
        self.prev.setEnabled(libre and self._page > 0)
        self.next.setEnabled(libre and (self._page+1)*PAGE < len(self.filas))
        self.all.setEnabled(libre and nuevos > len(self.seleccion))
        self.none.setEnabled(libre and bool(self.seleccion))
        self.save.setEnabled(libre and bool(self.huella and self.seleccion))
        self.close_button.setEnabled(libre)

    def _navegar(self, delta):
        self._page += delta
        self._render()

    def _marcar(self, item):
        if item.column() == 0:
            idx = item.data(Qt.ItemDataRole.UserRole)
            if item.checkState() == Qt.CheckState.Checked:
                self.seleccion.add(idx)
            else:
                self.seleccion.discard(idx)
            self._controls()

    def _seleccionar(self, todos):
        self.seleccion = {f["fila"] for f in self.filas if self._elegible(f)} if todos else set()
        self._render()

    def _start(self, fn, callback):
        self._task = _Task(fn)
        self._task.signals.resultado.connect(callback)
        self._controls()
        QThreadPool.globalInstance().start(self._task)

    def _preview(self):
        if self._task or not self.soles.isChecked():
            return
        self.filas, self.seleccion, self.huella, self._page = [], set(), None, 0
        self._render()
        self.message.setText("Validando archivo original y comparando con MySQL...")
        self._start(lambda: self.api.importar_consulta_sire(self.empresa_id, self.consulta), self._preview_done)

    @Slot(object, str)
    def _preview_done(self, result, error):
        self._task = None
        if error:
            self.message.setText(error)
        else:
            self.filas, self.huella = result["filas"], result["huella"]
            nuevos = result["nuevos"]
            existentes = sum(f["estado"] == "YA_REGISTRADO" for f in self.filas)
            self.message.setText(f"{nuevos} nuevos · {existentes} registrados · {len(self.filas)-nuevos-existentes} para revisar. Selecciona los que desees guardar.")
            if self._seleccion_previa:
                self.seleccion = {f["fila"] for f in self.filas if f["fila"] in self._seleccion_previa and self._elegible(f)}
                self.message.setText(self.message.text() + f" {len(self.seleccion)} aptos de la selección anterior; "
                                     f"{len(self._seleccion_previa)-len(self.seleccion)} no aptos para esta operación.")
        self._render()

    def _save(self):
        if self._task or not self.huella or not self.seleccion:
            return
        filas = [f for f in self.filas if f["fila"] in self.seleccion and self._elegible(f)]
        seleccion = sorted(f["fila"] for f in filas if f["estado"] == "NUEVO")
        self._existentes = {f["comprobante_id"] for f in filas if f["estado"] == "YA_REGISTRADO"}
        if self.contabilizar and not seleccion and self._existentes:
            self.comprobante_ids = set(self._existentes)
            self.accept()
            return
        if not seleccion:
            return
        if QMessageBox.question(self, "Confirmar importación local",
                                f"Registrar {len(seleccion)} comprobante(s) nuevos en MySQL para el RUC {self.consulta.ruc} y período {self.consulta.periodo}. ¿Continuar?") != QMessageBox.StandardButton.Yes:
            return
        huella = self.huella
        self.message.setText("Revalidando y guardando comprobantes en MySQL...")
        self._start(lambda: self.api.importar_consulta_sire(self.empresa_id, self.consulta,
                                                           huella=huella, seleccion=seleccion), self._save_done)

    @Slot(object, str)
    def _save_done(self, result, error):
        self._task = None
        self.huella, self.filas, self.seleccion, self._page = None, [], set(), 0
        self._render()
        if error:
            self.message.setText(error + " Vuelve a previsualizar antes de reintentar.")
        else:
            self.importados += result["importados"]
            if self.contabilizar:
                ids = result.get("comprobante_ids")
                if (not isinstance(ids, list) or len(ids) != result["importados"]
                        or any(type(i) is not int or i <= 0 for i in ids)):
                    self.message.setText("Comprobantes guardados, pero no se identificaron para contabilizar. "
                                         "Actualiza la API y vuelve a previsualizar.")
                    return
                self.comprobante_ids = self._existentes | set(ids)
                self.accept()
                return
            self.message.setText(f'{result["importados"]} comprobante(s) guardados. Consulta el módulo Comprobantes. No se modificó SUNAT.')
            QMessageBox.information(self, "Importación local", self.message.text())
            self.accept()

    def reject(self):
        if not self._task:
            super().reject()

    def closeEvent(self, event):
        if self._task:
            event.ignore()
        else:
            super().closeEvent(event)
