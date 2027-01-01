"""Consulta por lotes CPE mediante la API local individual ya protegida."""
from html import escape
from threading import Event

from PySide6.QtGui import QColor
from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal, Slot
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QHBoxLayout, QLabel, QProgressBar, QMessageBox,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QAbstractItemView,
)

from desktop.app.ui.theme import REVIEW_BG, REVIEW_TEXT
from desktop.app.services.cpe_batch import (
    KEYS, MAX_DOCUMENTOS, PENDIENTE, cargar_archivo_lote, consultar_lotes, analizar_carga_sire,
    guardar_plantilla, guardar_resultados, leer_lote,
)


class _LoteSignals(QObject):
    fila = Signal(int, object)
    terminado = Signal(str)
    lote = Signal(int, int, int)


class _LoteTask(QRunnable):
    def __init__(self, api, empresa_id, trabajos, cancelar):
        super().__init__()
        self.api, self.empresa_id, self.trabajos, self.cancelar = api, empresa_id, trabajos, cancelar
        self.signals = _LoteSignals()

    def run(self):
        estado = consultar_lotes(self.api, self.empresa_id, self.trabajos,
                                 self.cancelar, self.signals.fila.emit, self.signals.lote.emit)
        self.signals.terminado.emit(estado)


class CpeBatchDialog(QDialog):
    def __init__(self, empresa_id, api, parent=None):
        super().__init__(parent)
        self.empresa_id, self.api = empresa_id, api
        self.filas, self.resultados = [], []
        self._task = None
        self._cancelar = None
        self._page = 0
        self._origen = ""
        self._omitidos = []
        self._encontrados = 0
        self._no_seleccionados = 0
        self._iniciado = False
        self.setWindowTitle("Consulta masiva de CPE")
        self.resize(1250, 720)
        layout = QVBoxLayout(self)
        titulo = QLabel("Consulta masiva de comprobantes")
        titulo.setObjectName("pageTitle")
        layout.addWidget(titulo)
        nota = QLabel(
            f"Trae todos los comprobantes aptos desde SIRE. También puedes cargar un CSV o pegar "
            f"desde Excel (hasta {MAX_DOCUMENTOS} filas por archivo). Las consultas son de solo lectura."
        )
        nota.setTextFormat(Qt.TextFormat.PlainText)
        nota.setWordWrap(True)
        layout.addWidget(nota)
        archivos = QHBoxLayout()
        self.template_button = QPushButton("Guardar plantilla CSV")
        self.load_button = QPushButton("Cargar CSV")
        self.paste_button = QPushButton("Pegar tabla de Excel")
        self.sire_button = QPushButton('Traer desde SIRE')
        self.sire_button.setObjectName('primary')
        for button, slot in ((self.sire_button, self._traer_sire), (self.template_button, self._plantilla),
                             (self.load_button, self._cargar),
                             (self.paste_button, self._pegar)):
            button.clicked.connect(slot)
            archivos.addWidget(button)
        archivos.addStretch()
        self.omitidos_button = QPushButton("Ver omitidos")
        self.omitidos_button.clicked.connect(self._ver_omitidos)
        archivos.addWidget(self.omitidos_button)
        layout.addLayout(archivos)
        self.origen_label = QLabel()
        self.origen_label.setTextFormat(Qt.TextFormat.PlainText)
        self.origen_label.setWordWrap(True)
        self.origen_label.setObjectName("muted")
        self.origen_label.hide()
        layout.addWidget(self.origen_label)
        self.resumen = QLabel()
        self.resumen.setObjectName("summary")
        self.resumen.setWordWrap(True)
        layout.addWidget(self.resumen)
        self.table = QTableWidget(0, 11)
        self.table.setHorizontalHeaderLabels([
            "RUC emisor", "Tipo", "Serie", "Número", "Emisión", "Total", "Consulta",
            "Comprobante", "Estado RUC", "Domicilio", "Observaciones",
        ])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setStretchLastSection(True)
        for index, width in enumerate((115, 55, 65, 85, 105, 100, 150, 125, 115, 115)):
            self.table.setColumnWidth(index, width)
        layout.addWidget(self.table, 1)
        nav = QHBoxLayout()
        nav.addStretch()
        self.anterior = QPushButton("Anterior")
        self.anterior.clicked.connect(lambda: self._navegar(-1))
        self.pagina = QLabel()
        self.siguiente = QPushButton("Siguiente")
        self.siguiente.clicked.connect(lambda: self._navegar(1))
        for w in (self.anterior, self.pagina, self.siguiente):
            nav.addWidget(w)
        layout.addLayout(nav)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setFormat('%v de %m comprobantes · %p%')
        self.progress.setValue(0)
        layout.addWidget(self.progress)
        self.status = QLabel("Carga una lista y revísala antes de consultar.")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        acciones = QHBoxLayout()
        self.start_button = QPushButton("Consultar pendientes")
        self.start_button.setObjectName("primary")
        self.start_button.clicked.connect(self.consultar)
        self.stop_button = QPushButton("Pausar")
        self.stop_button.clicked.connect(self.detener)
        self.export_button = QPushButton("Exportar resultados CSV")
        self.export_button.clicked.connect(self._exportar)
        self.close_button = QPushButton("Cerrar")
        self.close_button.clicked.connect(self.reject)
        for button in (self.start_button, self.stop_button, self.export_button):
            acciones.addWidget(button)
        acciones.addStretch()
        acciones.addWidget(self.close_button)
        layout.addLayout(acciones)
        self._controles()
        self._actualizar_resumen()
        self._render_page()

    @property
    def busy(self):
        return self._task is not None

    def _pendientes(self):
        return [(i, datos) for i, datos in enumerate(self.filas)
                if self.resultados[i][0] in ("Pendiente", "Error de consulta")]

    def _controles(self):
        for button in (self.load_button, self.paste_button, self.template_button, self.sire_button, self.close_button):
            button.setEnabled(not self.busy)
        pendientes = len(self._pendientes())
        self.start_button.setEnabled(not self.busy and pendientes > 0)
        self.start_button.setText(("Reanudar" if self._iniciado else "Consultar") + f" {pendientes} pendientes" if pendientes else "Consultar pendientes")
        self.omitidos_button.setVisible(bool(self._omitidos))
        self.omitidos_button.setText(f"Ver {len(self._omitidos)} omitidos")
        self.stop_button.setEnabled(self.busy)
        self.export_button.setEnabled(not self.busy and any(r != PENDIENTE for r in self.resultados))

    def _cargar(self):
        path, _ = QFileDialog.getOpenFileName(self, "Abrir lote CPE", "", "CSV (*.csv)")
        if not path:
            return
        try:
            filas = cargar_archivo_lote(path)
            if self._confirmar_reemplazo(self):
                self._mostrar_lote(filas)
        except (ValueError, OSError) as error:
            detalle = str(error) if isinstance(error, ValueError) else "No se pudo leer el archivo."
            self.status.setText(f"No se cargó el nuevo lote: {detalle} Se conserva la lista anterior.")

    def _pegar(self):
        try:
            filas = leer_lote(QApplication.clipboard().text())
            if self._confirmar_reemplazo(self):
                self._mostrar_lote(filas)
        except ValueError as error:
            self.status.setText(f"No se cargó el nuevo lote: {error} Se conserva la lista anterior.")

    def _traer_sire(self):
        if self.busy:
            return
        from desktop.app.views.sire_periodos_view import SirePeriodosView

        class SelectorSire(QDialog):
            def reject(dialog):
                if not dialog.view.is_busy:
                    super().reject()

            def closeEvent(dialog, event):
                if dialog.view.is_busy:
                    event.ignore()
                else:
                    super().closeEvent(event)

        dialog = SelectorSire(self)
        dialog.setWindowTitle("Traer compras o ventas desde SIRE")
        dialog.resize(1100, 730)
        layout = QVBoxLayout(dialog)
        dialog.view = SirePeriodosView(self.empresa_id, self.api, dialog, seleccionar_cpe=self._recibir_sire)
        layout.addWidget(dialog.view)
        cerrar = QPushButton("Cancelar")
        cerrar.clicked.connect(dialog.reject)
        dialog.view.busy_changed.connect(lambda busy: cerrar.setEnabled(not busy))
        layout.addWidget(cerrar)
        dialog.exec()

    def _confirmar_reemplazo(self, parent):
        return not self.filas or QMessageBox.question(parent, "Reemplazar lista actual",
            "La nueva carga reemplazará los comprobantes y resultados actuales. "
            "Exporta los resultados antes si deseas conservarlos. ¿Continuar?"
            ) == QMessageBox.StandardButton.Yes

    def _recibir_sire(self, consulta, indices, parent):
        if self.busy:
            return False
        try:
            aptos, omitidos = analizar_carga_sire(consulta)
            filas = [aptos[i] for i in sorted(set(indices)) if i in aptos]
        except ValueError as exc:
            QMessageBox.warning(parent, "Carga desde SIRE", str(exc))
            return False
        if not filas:
            QMessageBox.warning(parent, "Carga desde SIRE", "No hay comprobantes aptos seleccionados.")
            return False
        if not self._confirmar_reemplazo(parent):
            return False
        detalle_omitidos = []
        for i, motivo in omitidos.items():
            d = consulta.documentos[i]
            emisor = consulta.ruc if consulta.libro == "rvie" else d.get("contraparte")
            detalle_omitidos.append(
                (str(i+1), str(emisor or ""),
                 f'{d.get("tipo") or ""} · {d.get("serie") or ""}-{d.get("numero") or ""}',
                 str(d.get("moneda") or "Sin moneda"),
                 str(d.get("total") if d.get("total") is not None else "no informado"), motivo))
        libro = "Compras · RCE" if consulta.libro == "rce" else "Ventas · RVIE"
        self._mostrar_lote(filas, origen=f"SIRE · {libro} · {consulta.periodo[:4]}/{consulta.periodo[4:]} · {consulta.origen}",
                           omitidos=detalle_omitidos, encontrados=len(consulta.documentos),
                           no_seleccionados=len(aptos)-len(filas))
        self.status.setText("Carga lista. Verifica los importes originales y pulsa Consultar. "
                            "Los lotes se procesarán automáticamente; puedes pausar cuando quieras.")
        return True

    def _ver_omitidos(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Comprobantes omitidos de SIRE")
        dialog.resize(960, 540)
        layout = QVBoxLayout(dialog)
        note = QLabel(f"{len(self._omitidos)} comprobantes requieren revisión y no se enviarán a la consulta CPE.")
        note.setWordWrap(True)
        layout.addWidget(note)
        table = QTableWidget(len(self._omitidos), 6)
        table.setHorizontalHeaderLabels(["Fila", "RUC emisor", "Comprobante", "Moneda", "Total", "Motivo de revisión"])
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.verticalHeader().hide()
        table.horizontalHeader().setStretchLastSection(True)
        for col, width in enumerate((55, 120, 145, 85, 100)):
            table.setColumnWidth(col, width)
        for row, valores in enumerate(self._omitidos):
            for col, valor in enumerate(valores):
                item = QTableWidgetItem(valor)
                item.setBackground(QColor(REVIEW_BG))
                item.setForeground(QColor(REVIEW_TEXT))
                item.setToolTip("<qt>" + escape(valor) + "</qt>")
                table.setItem(row, col, item)
        layout.addWidget(table, 1)
        cerrar = QPushButton("Cerrar")
        cerrar.clicked.connect(dialog.accept)
        layout.addWidget(cerrar)
        dialog.exec()

    def _mostrar_lote(self, filas, *, origen="", omitidos=None, encontrados=None, no_seleccionados=0):
        if self.busy:
            return
        self.filas = list(filas)
        self.resultados = [PENDIENTE] * len(filas)
        self._page = 0
        self._iniciado = False
        self._origen = origen
        self._omitidos = list(omitidos or [])
        self._encontrados = len(filas) if encontrados is None else encontrados
        self._no_seleccionados = no_seleccionados
        self.origen_label.setText(origen)
        self.origen_label.setVisible(bool(origen))
        self.progress.setRange(0, max(1, len(filas)))
        self.progress.setValue(0)
        self._render_page()
        self._actualizar_resumen()
        self.status.setText(f"{len(filas)} comprobantes listos. Revisa los datos y pulsa Consultar.")
        self._controles()

    def _navegar(self, delta):
        self._page += delta
        self._render_page()

    def _render_page(self):
        inicio = self._page * MAX_DOCUMENTOS
        visibles = self.filas[inicio:inicio+MAX_DOCUMENTOS]
        self.table.setUpdatesEnabled(False)
        try:
            self.table.setRowCount(len(visibles))
            for row, datos in enumerate(visibles):
                for columna, key in enumerate(KEYS):
                    self.table.setItem(row, columna, QTableWidgetItem(str(datos[key])))
                self._pintar_resultado(row, self.resultados[inicio+row])
        finally:
            self.table.setUpdatesEnabled(True)
        paginas = max(1, (len(self.filas)+MAX_DOCUMENTOS-1)//MAX_DOCUMENTOS)
        self.pagina.setText(f"Página {self._page+1} de {paginas} · {inicio+1 if visibles else 0}–{inicio+len(visibles)} de {len(self.filas)}")
        self.anterior.setEnabled(self._page > 0)
        self.siguiente.setEnabled(self._page+1 < paginas)

    def _actualizar_resumen(self):
        completadas = sum(r[0] == "Completada" for r in self.resultados)
        no_completadas = sum(r[0] == "No completada" for r in self.resultados)
        errores = sum(r[0] == "Error de consulta" for r in self.resultados)
        pendientes = len(self.filas)-completadas-no_completadas
        info = (f"{self._encontrados} encontrados  ·  {len(self.filas)} cargados  ·  "
                f"{len(self._omitidos)} omitidos  ·  {self._no_seleccionados} no seleccionados")
        if not self._origen:
            info = f"{len(self.filas)} cargados"
        lotes = (len(self.filas)+MAX_DOCUMENTOS-1)//MAX_DOCUMENTOS
        self.resumen.setText(info + f"  ·  {lotes} lotes\n"
            f"{completadas} consultados  ·  {no_completadas} no completados  ·  {pendientes} pendientes"
            + (f" ({errores} con error, reintentables)" if errores else ""))
        self.progress.setValue(completadas+no_completadas)

    @Slot(int, int, int)
    def _lote_activo(self, numero, total, cantidad):
        if self.busy and not self._cancelar.is_set():
            self.status.setText(f"Procesando lote {numero} de {total} · {cantidad} comprobantes. "
                                "Puedes pausar; se conservarán los resultados.")

    def consultar(self):
        pendientes = self._pendientes()
        if self.busy or not pendientes:
            return
        self._cancelar = Event()
        self._iniciado = True
        self._task = _LoteTask(self.api, self.empresa_id, pendientes, self._cancelar)
        self._task.signals.fila.connect(self._mostrar_resultado)
        self._task.signals.lote.connect(self._lote_activo)
        self._task.signals.terminado.connect(self._terminar)
        self.status.setText("Consultando SUNAT. Puedes detener el lote entre comprobantes.")
        self._controles()
        QThreadPool.globalInstance().start(self._task)

    def _pintar_resultado(self, row, valores):
        for columna, valor in enumerate(valores, 6):
            item = QTableWidgetItem(valor)
            item.setToolTip("<qt>" + escape(valor) + "</qt>")
            if columna == 6:
                colores = {"Completada": "#76e0b3", "No completada": "#ffd18b", "Error de consulta": "#ffab9e"}
                if valor in colores:
                    item.setForeground(QColor(colores[valor]))
            self.table.setItem(row, columna, item)

    @Slot(int, object)
    def _mostrar_resultado(self, fila, valores):
        self.resultados[fila] = valores
        row = fila - self._page * MAX_DOCUMENTOS
        if 0 <= row < self.table.rowCount():
            self._pintar_resultado(row, valores)
        self._actualizar_resumen()

    def detener(self):
        if self.busy:
            self._cancelar.set()
            self.stop_button.setEnabled(False)
            self.status.setText("Pausando: se conservará el resultado de la solicitud en curso.")

    @Slot(str)
    def _terminar(self, estado):
        self._task = None
        self._cancelar = None
        completadas = sum(r[0] == "Completada" for r in self.resultados)
        no_completadas = sum(r[0] == "No completada" for r in self.resultados)
        pendientes = len(self._pendientes())
        prefijo = {"completado": "Consulta finalizada.", "cancelado": "Consulta pausada; puedes reanudar.",
                   "error": "Consulta pausada por un error de conexión; puedes reanudar los pendientes."}[estado]
        self.status.setText(f"{prefijo} Con respuesta: {completadas}; no completadas: {no_completadas}; pendientes de consulta o reintento: {pendientes}.")
        self._actualizar_resumen()
        self._controles()

    def _plantilla(self):
        path, _ = QFileDialog.getSaveFileName(self, "Guardar plantilla", "plantilla_cpe.csv", "CSV (*.csv)")
        if path:
            try:
                guardar_plantilla(path)
                self.status.setText("Plantilla guardada. Completa sus seis columnas con datos originales del CPE.")
            except OSError:
                self.status.setText("No se pudo guardar la plantilla.")

    def _exportar(self):
        path, _ = QFileDialog.getSaveFileName(self, "Exportar resultados", "resultados_cpe.csv", "CSV (*.csv)")
        if path:
            try:
                guardar_resultados(path, self.filas, self.resultados)
                self.status.setText("Resultados exportados.")
            except (OSError, ValueError):
                self.status.setText("No se pudieron exportar los resultados.")

    def reject(self):
        if self.busy:
            self.detener()
            return
        super().reject()

    def closeEvent(self, event):
        if self.busy:
            self.detener()
            event.ignore()
            return
        super().closeEvent(event)
