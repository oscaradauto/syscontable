"""Libro Diario local: preparación, confirmación, consulta y exportación de asientos."""
import calendar
from html import escape
from datetime import date
from decimal import Decimal
import re

from PySide6.QtCore import QDate, QThreadPool, Qt, Signal, Slot
from PySide6.QtGui import QColor, QTextCharFormat
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDateEdit, QDialog, QFileDialog,
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from desktop.app.ui.theme import STATUS_COLORS
from desktop.app.services.libro_diario_export import filas_diario, guardar_diario_excel
from desktop.app.services.sunat_api_client import SunatApiError
from desktop.app.views.comprobante_import_view import _ApiTask
from desktop.app.views.plan_contable_view import abrir_plan_contable

PAGE = 150
MAX_SELECCION = 500


def _valido(periodo):
    return bool(re.fullmatch(r"[1-9][0-9]{3}(0[1-9]|1[0-2])", periodo))


def _texto(label, text):
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setText(text)


def _tabla(headers, widths=None):
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.setAlternatingRowColors(True)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.verticalHeader().hide()
    for i, ancho in enumerate(widths or []):
        t.setColumnWidth(i, ancho)
    return t


def _item(value):
    it = QTableWidgetItem(str(value))
    it.setToolTip(escape(str(value)))
    return it


def _detalle(parent, propuesta, encabezado):
    dialog = QDialog(parent)
    dialog.setWindowTitle("Detalle del asiento")
    dialog.resize(960, 360)
    layout = QVBoxLayout(dialog)
    msg = QLabel()
    _texto(msg, encabezado)
    layout.addWidget(msg)
    table = _tabla(["Cuenta", "Nombre", "Concepto", "Debe PEN", "Haber PEN"], [120, 280, 230, 130, 130])
    lineas = propuesta["lineas"]
    table.setRowCount(len(lineas))
    for i, l in enumerate(lineas):
        for j, k in enumerate(("cuenta_codigo", "cuenta_nombre", "concepto", "debe", "haber")):
            table.setItem(i, j, _item(l[k]))
    layout.addWidget(table, 1)
    debe = sum((Decimal(l["debe"]) for l in lineas), Decimal(0))
    haber = sum((Decimal(l["haber"]) for l in lineas), Decimal(0))
    total = QLabel(f"Debe: S/ {debe:,.2f} · Haber: S/ {haber:,.2f}")
    layout.addWidget(total)
    close = QPushButton("Cerrar")
    close.clicked.connect(dialog.accept)
    layout.addWidget(close)
    dialog.exec()


class DiarioPrepararDialog(QDialog):
    def __init__(self, empresa_id, periodo, api, parent=None, *, libro_fijo=None, comprobante_ids=None):
        super().__init__(parent)
        self.empresa_id, self.periodo, self.api = empresa_id, periodo, api
        self.libro_fijo = libro_fijo
        self.comprobante_ids = frozenset(comprobante_ids) if comprobante_ids is not None else None
        self._task = None
        self._catalogo = []
        self._filas = []
        self._seleccion = set()
        self._page = 0
        self.registrados = 0
        self.setWindowTitle(f"Preparar asientos · {periodo[:4]}/{periodo[4:]}")
        self.resize(1280, 720)
        layout = QVBoxLayout(self)
        header = QLabel("Preparar asientos de compras y ventas")
        header.setObjectName("pageTitle")
        layout.addWidget(header)
        note = QLabel()
        _texto(note, "Reconocimiento del comprobante en PEN. No genera cobros, pagos, destino de compras ni costo de ventas. Solo contabiliza documentos ordinarios que hayas revisado.")
        layout.addWidget(note)
        self.libro = QComboBox()
        self.libro.addItem("Compras · RCE", "rce")
        self.libro.addItem("Ventas · RVIE", "rvie")
        if libro_fijo is not None:
            self.libro.setCurrentIndex(self.libro.findData(libro_fijo))
            self.libro.setEnabled(False)
        self.contra = QComboBox()
        self.igv = QComboBox()
        self.fecha_manual = QCheckBox("Usar una fecha contable específica para el lote")
        self.fecha = QDateEdit()
        self.fecha.setDisplayFormat("dd/MM/yyyy")
        self.fecha.setCalendarPopup(True)
        # Mantener legibles los fines de semana del calendario en el tema oscuro.
        fin_de_semana = QTextCharFormat()
        fin_de_semana.setForeground(QColor("#ffab9e"))
        calendario = self.fecha.calendarWidget()
        for dia in (Qt.DayOfWeek.Saturday, Qt.DayOfWeek.Sunday):
            calendario.setWeekdayTextFormat(dia, fin_de_semana)
        y, m = int(periodo[:4]), int(periodo[4:])
        self.fecha.setDateRange(QDate(y, m, 1), QDate(y, m, calendar.monthrange(y, m)[1]))
        self.fecha.setDate(QDate(y, m, calendar.monthrange(y, m)[1]))
        form = QFormLayout()
        form.addRow("Origen:", self.libro)
        form.addRow("Contrapartida comercial:", self.contra)
        form.addRow("Cuenta IGV (si corresponde):", self.igv)
        form.addRow(self.fecha_manual, self.fecha)
        layout.addLayout(form)
        self.plan = QPushButton("Abrir plan contable")
        self.plan.clicked.connect(self._plan)
        self.preview = QPushButton("Previsualizar asientos")
        self.preview.setObjectName("primary")
        self.preview.clicked.connect(self._preview)
        controls = QHBoxLayout()
        controls.addWidget(self.plan)
        controls.addWidget(self.preview, 1)
        layout.addLayout(controls)
        self.message = QLabel()
        _texto(self.message, "Selecciona las cuentas del lote. Si la fecha no se especifica, se usa la emisión solo dentro del período.")
        layout.addWidget(self.message)
        self.table = _tabla(["Incluir", "Documento", "Contraparte", "Emisión", "Total", "Cuenta principal", "Estado", "Detalle"],
                            [65, 150, 150, 115, 115, 120, 110, 420])
        self.table.itemChanged.connect(self._marcar)
        self.table.itemDoubleClicked.connect(self._detalle_fila)
        layout.addWidget(self.table, 1)
        nav = QHBoxLayout()
        self.todos = QPushButton("Seleccionar hasta 500 listos")
        self.todos.clicked.connect(self._todos)
        self.ninguno = QPushButton("Desmarcar")
        self.ninguno.clicked.connect(self._ninguno)
        self.prev = QPushButton("Anterior")
        self.prev.clicked.connect(lambda: self._navegar(-1))
        self.next = QPushButton("Siguiente")
        self.next.clicked.connect(lambda: self._navegar(1))
        self.page = QLabel()
        for widget in (self.todos, self.ninguno, self.prev, self.page, self.next):
            nav.addWidget(widget)
        layout.addLayout(nav)
        self.revisado = QCheckBox("He revisado los asientos, el tratamiento del IGV y las cuentas elegidas. Comprendo que no se enviarán a SUNAT.")
        self.revisado.toggled.connect(self._sync)
        layout.addWidget(self.revisado)
        actions = QHBoxLayout()
        self.save = QPushButton("Confirmar y registrar asientos")
        self.save.setObjectName("primary")
        self.save.clicked.connect(self._save)
        self.close_button = QPushButton("Cerrar")
        self.close_button.clicked.connect(self.reject)
        actions.addWidget(self.save, 1)
        actions.addWidget(self.close_button)
        layout.addLayout(actions)
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        self.libro.currentIndexChanged.connect(self._cargar_combos)
        self.contra.currentIndexChanged.connect(self._invalidar)
        self.igv.currentIndexChanged.connect(self._invalidar)
        self.fecha_manual.toggled.connect(self._invalidar)
        self.fecha.dateChanged.connect(self._invalidar)
        self._cargar_catalogo()

    def _cargar_catalogo(self):
        error = ""
        try:
            cuentas = self.api.listar_cuentas(self.empresa_id)
            if not isinstance(cuentas, list):
                raise ValueError("No se pudo cargar el catálogo contable.")
            self._catalogo = cuentas
        except (SunatApiError, ValueError) as exc:
            self._catalogo = []
            error = str(exc)
        self._cargar_combos()
        if error:
            _texto(self.message, error)

    def _plan(self):
        abrir_plan_contable(self, self.empresa_id, self.api)
        self._cargar_catalogo()

    def _cargar_combos(self, *_):
        for combo in (self.contra, self.igv):
            combo.blockSignals(True)
            combo.clear()
        self.contra.addItem("Selecciona cuenta...", None)
        self.igv.addItem("Sin IGV en los comprobantes seleccionados", None)
        prefijos = ("12", "13") if self.libro.currentData() == "rvie" else ("42", "43")
        for c in self._catalogo:
            if not c["activa"] or not c["imputable"]:
                continue
            codigo, nombre = c["codigo"], c["nombre"]
            if codigo.startswith(prefijos):
                self.contra.addItem(codigo + " · " + nombre, codigo)
            if codigo.startswith("4011"):
                self.igv.addItem(codigo + " · " + nombre, codigo)
        for combo in (self.contra, self.igv):
            combo.blockSignals(False)
        self._invalidar()
        if self.contra.count() == 1:
            _texto(self.message, "Faltan cuentas comerciales imputables. Abre el plan contable y registra las cuentas comerciales requeridas.")

    def _datos(self):
        return {"libro": self.libro.currentData(), "cuenta_contrapartida": self.contra.currentData(),
                "cuenta_igv": self.igv.currentData(),
                "fecha_contable": self.fecha.date().toString("yyyy-MM-dd") if self.fecha_manual.isChecked() else None}

    def _invalidar(self, *_):
        self._filas, self._seleccion, self._page = [], set(), 0
        self.revisado.setChecked(False)
        _texto(self.message, "Selecciona las cuentas y previsualiza el lote.")
        self._render()

    def _render(self):
        self.table.blockSignals(True)
        rows = self._filas[self._page*PAGE:(self._page+1)*PAGE]
        self.table.setRowCount(len(rows))
        for i, f in enumerate(rows):
            check = QTableWidgetItem()
            check.setData(Qt.ItemDataRole.UserRole, f["comprobante_id"])
            check.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable
                           if f["estado"] == "LISTO" else Qt.ItemFlag.NoItemFlags)
            check.setCheckState(Qt.CheckState.Checked if f["comprobante_id"] in self._seleccion else Qt.CheckState.Unchecked)
            self.table.setItem(i, 0, check)
            for j, v in enumerate((f"{f['tipo']} / {f['serie']}-{f['numero']}", f["contraparte"],
                                    f["fecha_emision"], f"{f['total']} {f['moneda']}", f["cuenta_principal"],
                                    f["estado"], f["detalle"]), 1):
                item = _item(v)
                if j == 6 and v in STATUS_COLORS:
                    item.setForeground(QColor(STATUS_COLORS[v]))
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                self.table.setItem(i, j, item)
        self.table.blockSignals(False)
        self._sync()

    def _sync(self, *_):
        libre = self._task is None
        n = sum(f["estado"] == "LISTO" for f in self._filas)
        for w in (self.libro, self.contra, self.igv, self.fecha_manual, self.plan, self.table, self.close_button):
            w.setEnabled(libre)
        self.libro.setEnabled(libre and self.libro_fijo is None)
        self.fecha.setEnabled(libre and self.fecha_manual.isChecked())
        self.preview.setEnabled(libre and self.contra.currentData() is not None)
        self.todos.setEnabled(libre and len(self._seleccion) < min(n, MAX_SELECCION))
        self.ninguno.setEnabled(libre and bool(self._seleccion))
        self.prev.setEnabled(libre and self._page > 0)
        self.next.setEnabled(libre and (self._page+1)*PAGE < len(self._filas))
        self.page.setText(f"{len(self._seleccion)} seleccionados · Página {self._page+1}/{max(1,(len(self._filas)+PAGE-1)//PAGE)}")
        self.revisado.setEnabled(libre and bool(self._seleccion))
        self.save.setEnabled(libre and bool(self._seleccion) and self.revisado.isChecked())

    def _todos(self):
        self._seleccion = {f["comprobante_id"] for f in [f for f in self._filas if f["estado"] == "LISTO"][:MAX_SELECCION]}
        self.revisado.setChecked(False)
        self._render()

    def _ninguno(self):
        self._seleccion.clear()
        self.revisado.setChecked(False)
        self._render()

    def _marcar(self, item):
        if item.column() != 0 or self._task:
            return
        idx = item.data(Qt.ItemDataRole.UserRole)
        if item.checkState() == Qt.CheckState.Checked:
            if len(self._seleccion) >= MAX_SELECCION:
                self._render()
                _texto(self.message, "Selecciona hasta 500 asientos por lote.")
                return
            self._seleccion.add(idx)
        else:
            self._seleccion.discard(idx)
        self.revisado.setChecked(False)
        self._sync()

    def _navegar(self, delta):
        self._page += delta
        self._render()

    def _detalle_fila(self, item):
        f = self._filas[self._page*PAGE + item.row()]
        if f["propuesta"]:
            p = f["propuesta"]
            _detalle(self, p, f"{p['glosa']} · {p['fecha_contable']} · {f['razon_social']}")
        else:
            QMessageBox.information(self, "Estado del comprobante", f["detalle"])

    def _start(self, fn, callback):
        self._task = _ApiTask(fn)
        self._task.signals.result.connect(callback)
        self._task.signals.error.connect(self._error)
        self._sync()
        QThreadPool.globalInstance().start(self._task)

    def _preview(self):
        if self._task or self.contra.currentData() is None:
            return
        self._invalidar()
        datos = self._datos()
        _texto(self.message, "Preparando asientos y validando cuentas, fechas e importes...")
        self._start(lambda: self.api.preparar_diario(self.empresa_id, self.periodo, datos), self._preview_done)

    @Slot(object)
    def _preview_done(self, result):
        self._task = None
        if (not isinstance(result, dict) or result.get("empresa_id") != self.empresa_id
                or result.get("periodo") != self.periodo or result.get("libro") != self.libro.currentData()
                or not isinstance(result.get("filas"), list)):
            self._error("Respuesta no corresponde a la empresa, libro o período.")
            return
        self._filas = [f for f in result["filas"] if self.comprobante_ids is None
                       or f["comprobante_id"] in self.comprobante_ids]
        n = sum(f["estado"] == "LISTO" for f in self._filas)
        registrados = sum(f["estado"] == "REGISTRADO" for f in self._filas)
        _texto(self.message, f"{n} listos · {registrados} registrados · {len(self._filas)-n-registrados} para revisar. Doble clic para revisar las líneas del asiento.")
        self._render()

    @Slot(str)
    def _error(self, error):
        self._task = None
        self._invalidar()
        _texto(self.message, error + " Vuelve a previsualizar.")

    def _save(self):
        if self._task or not self._seleccion or not self.revisado.isChecked():
            return
        selected = [f for f in self._filas if f["comprobante_id"] in self._seleccion and f["estado"] == "LISTO"]
        total = sum((Decimal(f["propuesta"]["total"]) for f in selected), Decimal(0))
        if QMessageBox.question(self, "Confirmar asientos locales",
                f"Registrar {len(selected)} asiento(s) en MySQL. Debe y Haber: S/ {total:,.2f} cada uno. "
                "Los asientos registrados no se editan ni eliminan desde este módulo. ¿Confirmar?"
        ) != QMessageBox.StandardButton.Yes:
            return
        datos = dict(self._datos(), confirmado=True,
                     seleccion=[{"comprobante_id": f["comprobante_id"], "huella": f["huella"]} for f in selected])
        _texto(self.message, "Revalidando datos y guardando asientos en una transacción...")
        self._start(lambda: self.api.confirmar_diario(self.empresa_id, self.periodo, datos), self._save_done)

    @Slot(object)
    def _save_done(self, result):
        self._task = None
        if not isinstance(result, dict) or type(result.get("registrados")) is not int or result["registrados"] < 1:
            self._error("No se pudo verificar el resultado. Consulta el diario antes de reintentar.")
            return
        self.registrados += result["registrados"]
        self.accept()

    def reject(self):
        if not self._task:
            super().reject()

    def closeEvent(self, event):
        if self._task:
            event.ignore()
        else:
            super().closeEvent(event)


class LibroDiarioView(QWidget):
    busy_changed = Signal(bool)

    def __init__(self, empresa_id, api, parent=None):
        super().__init__(parent)
        self.empresa_id, self.api = empresa_id, api
        self._task = None
        self._resultado = None
        self._filas = []
        self._page = 0
        self._operacion = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 18)
        titulo = QLabel("Libro Diario")
        titulo.setObjectName("pageTitle")
        layout.addWidget(titulo)
        nota = QLabel()
        _texto(nota, "Consulta los asientos contables registrados localmente. Prepara nuevos asientos a partir de compras y ventas clasificadas.")
        layout.addWidget(nota)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Período (AAAAMM):"))
        self.periodo = QLineEdit(date.today().strftime("%Y%m"))
        self.periodo.setMaxLength(6)
        self.periodo.textChanged.connect(self._cambiar_periodo)
        bar.addWidget(self.periodo, 1)
        self.consultar = QPushButton("Consultar diario")
        self.consultar.clicked.connect(self.cargar)
        bar.addWidget(self.consultar)
        self.preparar = QPushButton("Preparar asientos")
        self.preparar.setObjectName("primary")
        self.preparar.clicked.connect(self._preparar)
        bar.addWidget(self.preparar)
        layout.addLayout(bar)
        self.message = QLabel()
        _texto(self.message, "Selecciona el período y consulta los asientos.")
        layout.addWidget(self.message)
        self.table = _tabla(["Asiento", "Fecha", "Documento", "Cuenta", "Nombre", "Debe PEN", "Haber PEN", "Glosa"],
                            [85, 108, 155, 105, 240, 130, 130, 270])
        self.table.itemDoubleClicked.connect(self._detalle_fila)
        layout.addWidget(self.table, 1)
        nav = QHBoxLayout()
        self.exportar = QPushButton("Exportar diario Excel")
        self.exportar.clicked.connect(self._exportar)
        nav.addWidget(self.exportar)
        nav.addStretch()
        self.prev = QPushButton("Anterior")
        self.prev.clicked.connect(lambda: self._nav(-1))
        self.next = QPushButton("Siguiente")
        self.next.clicked.connect(lambda: self._nav(1))
        self.page = QLabel()
        for w in (self.prev, self.page, self.next):
            nav.addWidget(w)
        layout.addLayout(nav)
        self._render()

    @property
    def is_busy(self):
        return self._task is not None

    def _sync(self):
        libre = not self.is_busy
        valido = _valido(self.periodo.text())
        self.periodo.setEnabled(libre)
        self.consultar.setEnabled(libre and valido)
        self.preparar.setEnabled(libre and valido)
        self.exportar.setEnabled(libre and bool(self._filas))
        self.prev.setEnabled(libre and self._page > 0)
        self.next.setEnabled(libre and (self._page+1)*PAGE < len(self._filas))
        self.page.setText(f"{len(self._filas)} líneas · Página {self._page+1}/{max(1,(len(self._filas)+PAGE-1)//PAGE)}")

    def _cambiar_periodo(self, *_):
        self._resultado, self._filas, self._page = None, [], 0
        _texto(self.message, "Consulta el período seleccionado.")
        self._render()

    def _nav(self, delta):
        self._page += delta
        self._render()

    def _render(self):
        rows = self._filas[self._page*PAGE:(self._page+1)*PAGE]
        self.table.setRowCount(len(rows))
        for i, f in enumerate(rows):
            for j, v in enumerate((f[0], f[1], f"{f[3]} / {f[4]}-{f[5]}", f[9], f[10], f"{f[12]:.2f}", f"{f[13]:.2f}", f[8])):
                self.table.setItem(i, j, _item(v))
        self._sync()

    def _start(self, fn, callback):
        self._task = _ApiTask(fn)
        self._task.signals.result.connect(callback)
        self._task.signals.error.connect(self._error)
        self._sync()
        self.busy_changed.emit(True)
        QThreadPool.globalInstance().start(self._task)

    def cargar(self):
        if self.is_busy or not _valido(self.periodo.text()):
            return
        self._cambiar_periodo()
        _texto(self.message, "Consultando asientos registrados en MySQL...")
        periodo = self.periodo.text()
        self._operacion = "consulta"
        self._start(lambda: self.api.consultar_libro_diario(self.empresa_id, periodo), self._carga_done)

    def _finish(self):
        self._task = None
        self.busy_changed.emit(False)
        self._sync()

    @Slot(object)
    def _carga_done(self, result):
        self._finish()
        if (not isinstance(result, dict) or result.get("empresa_id") != self.empresa_id
                or result.get("periodo") != self.periodo.text() or not isinstance(result.get("asientos"), list)):
            self._error("Respuesta del diario no corresponde a la empresa y período.")
            return
        self._resultado = result
        self._filas = list(filas_diario(result))
        self._page = 0
        no_cuadrados = sum(not a["cuadrado"] for a in result["asientos"])
        _texto(self.message, f'{len(result["asientos"])} asientos · Debe S/ {Decimal(result["total_debe"]):,.2f} · Haber S/ {Decimal(result["total_haber"]):,.2f}'
                             + (f" · Revisar {no_cuadrados} asientos no cuadrados." if no_cuadrados else ""))
        self._render()

    @Slot(str)
    def _error(self, error):
        self._finish()
        if self._operacion == "consulta":
            self._resultado, self._filas, self._page = None, [], 0
            self._render()
        _texto(self.message, error)

    def _detalle_fila(self, item):
        if self._resultado:
            asiento_id = self._filas[self._page*PAGE + item.row()][0]
            a = next(a for a in self._resultado["asientos"] if str(a["id"]) == asiento_id)
            _detalle(self, a, f"Asiento local #{a['id']} · {a['glosa']} · {a['fecha_contable']}")

    def _preparar(self):
        if self.is_busy or not _valido(self.periodo.text()):
            return
        dialog = DiarioPrepararDialog(self.empresa_id, self.periodo.text(), self.api, self)
        dialog.exec()
        if dialog.registrados:
            QMessageBox.information(self, "Libro Diario", f"{dialog.registrados} asientos registrados en MySQL. Sin cambios en SUNAT.")
            self.cargar()

    def _exportar(self):
        if self.is_busy or not self._resultado or not self._filas:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Exportar Libro Diario",
                    f"Diario_{self._resultado['ruc']}_{self.periodo.text()}.xlsx", "Excel (*.xlsx)")
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        result = self._resultado
        self._operacion = "exportar"
        _texto(self.message, "Generando Excel de todas las líneas del período...")
        self._start(lambda: guardar_diario_excel(path, result), self._export_done)

    @Slot(object)
    def _export_done(self, _):
        self._finish()
        _texto(self.message, "Excel del diario guardado. No es un archivo de presentación SUNAT.")
