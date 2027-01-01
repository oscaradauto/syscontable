"""Consulta por lotes CPE mediante la API local individual ya protegida."""
from html import escape
from threading import Event

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal, Slot
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QHBoxLayout, QLabel, QProgressBar, QMessageBox,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QAbstractItemView,
)

from desktop.app.services.cpe_batch import (
    KEYS, MAX_DOCUMENTOS, PENDIENTE, cargar_archivo_lote, consultar_lote,
    guardar_plantilla, guardar_resultados, leer_lote, lote_desde_sire,
)


class _LoteSignals(QObject):
    fila = Signal(int, object)
    terminado = Signal(str)


class _LoteTask(QRunnable):
    def __init__(self, api, empresa_id, trabajos, cancelar):
        super().__init__()
        self.api, self.empresa_id, self.trabajos, self.cancelar = api, empresa_id, trabajos, cancelar
        self.signals = _LoteSignals()

    def run(self):
        estado = consultar_lote(self.api, self.empresa_id, self.trabajos,
                               self.cancelar, self.signals.fila.emit)
        self.signals.terminado.emit(estado)


class CpeBatchDialog(QDialog):
    def __init__(self, empresa_id, api, parent=None):
        super().__init__(parent)
        self.empresa_id, self.api = empresa_id, api
        self.filas, self.resultados = [], []
        self._task = None
        self._cancelar = None
        self.setWindowTitle("Consulta masiva de CPE")
        self.resize(1160, 640)
        layout = QVBoxLayout(self)
        nota = QLabel(
            f"Carga un CSV UTF-8 o pega desde Excel la tabla con los encabezados de la plantilla. "
            f"Hasta {MAX_DOCUMENTOS} comprobantes por lote. Las consultas se realizan una por una; "
            "no se modifican comprobantes."
        )
        nota.setTextFormat(Qt.TextFormat.PlainText)
        nota.setWordWrap(True)
        layout.addWidget(nota)
        archivos = QHBoxLayout()
        self.template_button = QPushButton("Guardar plantilla CSV")
        self.load_button = QPushButton("Cargar CSV")
        self.paste_button = QPushButton("Pegar tabla de Excel")
        self.sire_button = QPushButton('Traer desde SIRE')
        for button, slot in ((self.sire_button, self._traer_sire), (self.template_button, self._plantilla),
                             (self.load_button, self._cargar),
                             (self.paste_button, self._pegar)):
            button.clicked.connect(slot)
            archivos.addWidget(button)
        archivos.addStretch()
        layout.addLayout(archivos)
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
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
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
        self.stop_button = QPushButton("Detener")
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

    @property
    def busy(self):
        return self._task is not None

    def _pendientes(self):
        return [(i, datos) for i, datos in enumerate(self.filas)
                if self.resultados[i][0] in ("Pendiente", "Error de consulta")]

    def _controles(self):
        for button in (self.load_button, self.paste_button, self.template_button, self.sire_button, self.close_button):
            button.setEnabled(not self.busy)
        self.start_button.setEnabled(not self.busy and bool(self._pendientes()))
        self.stop_button.setEnabled(self.busy)
        self.export_button.setEnabled(not self.busy and any(r != PENDIENTE for r in self.resultados))

    def _cargar(self):
        path, _ = QFileDialog.getOpenFileName(self, "Abrir lote CPE", "", "CSV (*.csv)")
        if not path:
            return
        try:
            self._mostrar_lote(cargar_archivo_lote(path))
        except (ValueError, OSError) as error:
            detalle = str(error) if isinstance(error, ValueError) else "No se pudo leer el archivo."
            self.status.setText(f"No se cargó el nuevo lote: {detalle} Se conserva la lista anterior.")

    def _pegar(self):
        try:
            self._mostrar_lote(leer_lote(QApplication.clipboard().text()))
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

    def _recibir_sire(self, consulta, indices, parent):
        if self.busy:
            return False
        try:
            filas, omitidos = lote_desde_sire(consulta, indices)
        except ValueError as exc:
            QMessageBox.warning(parent, "Carga desde SIRE", str(exc))
            return False
        if not filas:
            QMessageBox.warning(parent, "Carga desde SIRE", "No hay comprobantes aptos. " +
                                ("\n" + omitidos[0][1] if omitidos else ""))
            return False
        resumen = (f"{len(filas)} comprobante(s) de {consulta.libro.upper()} · {consulta.periodo}. "
                   f"{len(omitidos)} omitido(s).")
        motivos = "\n".join(f"Fila {n}: {motivo}" for n, motivo in omitidos[:5])
        if len(omitidos) > 5:
            motivos += "\nHay más filas omitidas."
        if QMessageBox.question(parent, "Confirmar carga CPE",
                resumen + ("\n" + motivos if motivos else "") +
                "\nVerifica que el importe sea el total original de cada CPE. "
                "Se reemplazará el lote actual; no se consultará SUNAT todavía. ¿Continuar?"
                ) != QMessageBox.StandardButton.Yes:
            return False
        self._mostrar_lote(filas)
        self.status.setText(resumen + " Revisa los datos y pulsa Consultar pendientes.")
        return True

    def _mostrar_lote(self, filas):
        if self.busy:
            return
        self.filas = filas
        self.resultados = [PENDIENTE] * len(filas)
        self.table.setRowCount(len(filas))
        for fila, datos in enumerate(filas):
            for columna, key in enumerate(KEYS):
                self.table.setItem(fila, columna, QTableWidgetItem(str(datos[key])))
            self._mostrar_resultado(fila, PENDIENTE)
        self.progress.setRange(0, len(filas))
        self.progress.setValue(0)
        self.status.setText(f"{len(filas)} comprobantes listos. Revisa los datos y pulsa Consultar pendientes.")
        self._controles()

    def consultar(self):
        pendientes = self._pendientes()
        if self.busy or not pendientes:
            return
        self._cancelar = Event()
        self._task = _LoteTask(self.api, self.empresa_id, pendientes, self._cancelar)
        self._task.signals.fila.connect(self._mostrar_resultado)
        self._task.signals.terminado.connect(self._terminar)
        self.status.setText("Consultando SUNAT. Puedes detener el lote entre comprobantes.")
        self._controles()
        QThreadPool.globalInstance().start(self._task)

    @Slot(int, object)
    def _mostrar_resultado(self, fila, valores):
        self.resultados[fila] = valores
        for columna, valor in enumerate(valores, 6):
            item = QTableWidgetItem(valor)
            item.setToolTip("<qt>" + escape(valor) + "</qt>")
            self.table.setItem(fila, columna, item)
        self.progress.setValue(len(self.filas) - len(self._pendientes()))

    def detener(self):
        if self.busy:
            self._cancelar.set()
            self.stop_button.setEnabled(False)
            self.status.setText("Deteniendo: se conservará el resultado de la solicitud en curso.")

    @Slot(str)
    def _terminar(self, estado):
        self._task = None
        self._cancelar = None
        completadas = sum(r[0] == "Completada" for r in self.resultados)
        no_completadas = sum(r[0] == "No completada" for r in self.resultados)
        pendientes = len(self._pendientes())
        prefijo = {"completado": "Lote finalizado.", "cancelado": "Lote detenido.",
                   "error": "Lote pausado por un error de consulta; no se reintentó automáticamente."}[estado]
        self.status.setText(f"{prefijo} Con respuesta: {completadas}; no completadas: {no_completadas}; pendientes de consulta o reintento: {pendientes}.")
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
