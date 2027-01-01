"""Ventana de revisión SIRE. Las decisiones se exportan como borradores locales."""
from base64 import b64decode
from io import BytesIO
from zipfile import is_zipfile
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, Signal, QStandardPaths
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QInputDialog, QMessageBox, QPushButton, QPlainTextEdit, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from desktop.app.services.sunat_api_client import SunatApiError
from desktop.app.services.sire_archivo_local import inspeccionar_archivo, guardar_archivo_exacto
from desktop.app.views.sire_archivo_preview import SireArchivoPreview
from desktop.app.services.sire_descarga import MAX_PAQUETE, preparar_consulta
from desktop.app.views.sire_consulta_dialog import SireConsultaDialog
from desktop.app.views.sire_cpe_dialog import SireCpeDialog
from desktop.app.services.sire_revision_local import (
    anotar_historial, guardar_borrador, leer_borrador, leer_historial, ruta_historial, verificar_preparacion, exportar_revision_csv,
)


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


def _original_desde_respuesta(result):
    encoded = result.get("archivo_b64")
    if not isinstance(encoded, str) or len(encoded) > (MAX_PAQUETE + 2) // 3 * 4:
        raise ValueError("Descarga original no disponible o demasiado grande.")
    data = b64decode(encoded, validate=True)
    if not data or len(data) > MAX_PAQUETE:
        raise ValueError("Descarga original vacía o demasiado grande.")
    if not is_zipfile(BytesIO(data)) and (result.get("extension") != "txt" or data.startswith(b"PK") or b"\x00" in data):
        raise ValueError("No se recibió un TXT/ZIP reconocible.")
    return data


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
        "fecha_comparacion_utc": comparacion.get("fecha_comparacion_utc") or datetime.now(timezone.utc).isoformat(),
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


class _HistorialLocal:
    """Historial de la aplicación, no constancia de SUNAT."""
    def _historial_path(self):
        root = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
        if not root:
            raise OSError("No se encontró una carpeta de datos local.")
        return ruta_historial(root, self.empresa_id, self.libro, self.periodo)

    def _anotar(self, accion, resultado, ticket=None, decision=None):
        try:
            anotar_historial(self._historial_path(), accion, resultado, ticket, decision)
        except (OSError, ValueError):
            self.message.setText(self.message.text() + " No se pudo escribir el historial local.")

    def _mostrar_historial(self):
        try:
            eventos = leer_historial(self._historial_path())
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Historial local", str(exc))
            return
        dialog = QDialog(self)
        dialog.resize(850, 460)
        dialog.setWindowTitle(f"Historial local {self.libro.upper()} · {self.periodo}")
        layout = QVBoxLayout(dialog)
        aviso = QLabel("Últimos 200 eventos de este equipo y período. "
                       "No constituye un registro oficial de operaciones SUNAT.")
        aviso.setWordWrap(True)
        layout.addWidget(aviso)
        table = QTableWidget(len(eventos), 5)
        table.setHorizontalHeaderLabels(["Fecha UTC", "Acción", "Resultado", "Ticket", "Decisión"])
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setStretchLastSection(True)
        for row, evento in enumerate(eventos):
            for col, key in enumerate(("fecha_utc", "accion", "resultado", "ticket", "decision")):
                table.setItem(row, col, QTableWidgetItem(str(evento.get(key) or "—")))
        layout.addWidget(table)
        cerrar = QPushButton("Cerrar")
        cerrar.clicked.connect(dialog.accept)
        layout.addWidget(cerrar)
        dialog.exec()


class SirePropuestaDialog(QDialog, _HistorialLocal):
    def __init__(self, api, empresa_id, libro, periodo, estado_periodo, parent=None, *, simulado=False):
        super().__init__(parent)
        self.api, self.empresa_id, self.libro, self.periodo = api, empresa_id, libro, periodo
        self.simulado = simulado
        self.seleccionar_cpe = None
        self.abrir_al_terminar = False
        self._db_label = "SQLite de prueba" if simulado else "MySQL"
        self._busy = False
        self._task = None
        self._comparison = None
        self._recuperado = False
        self._op = None
        self._zip_descargado = None
        self._source = ""
        self._original = None
        self._consulta_cache = None
        self._nombre_original = "registro.txt"
        self._pending_file = None
        self._filtered = []
        self._page = 0
        self.setWindowTitle(f"Revisión de propuesta {libro.upper()} · {periodo}" + (" · SIMULACIÓN" if simulado else ""))
        self.resize(1180, 760)
        self.setMinimumSize(760, 550)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        title = QLabel(f"Propuesta {libro.upper()} · {periodo[:4]} / {periodo[4:]}")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        status = QLabel(f"Estado del período SUNAT: {estado_periodo}. Consulta y preparación tributaria local, sin envío. "
                        "Pendientes: certificación de envíos reales y presentación definitiva.")
        status.setWordWrap(True)
        status.setTextFormat(Qt.TextFormat.PlainText)
        status.setObjectName("muted")
        layout.addWidget(status)
        if simulado:
            aviso = QLabel("MODO DE PRUEBAS · Empresa ficticia · SQLite temporal · Sin red ni envío a SUNAT")
            aviso.setStyleSheet("background: #694617; color: #fff0ce; padding: 9px; font-weight: bold;")
            aviso.setWordWrap(True)
            layout.addWidget(aviso)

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
        acciones = QHBoxLayout()
        self.resume_button = QPushButton("Abrir borrador local")
        self.resume_button.clicked.connect(self._open_draft)
        acciones.addWidget(self.resume_button)
        self.history_button = QPushButton("Historial local")
        self.history_button.clicked.connect(self._mostrar_historial)
        acciones.addWidget(self.history_button)
        self.operations_button = QPushButton("Operaciones de prueba" if simulado else "Preparaciones guardadas")
        self.operations_button.clicked.connect(self._listar_operaciones)
        acciones.addWidget(self.operations_button)
        # La consulta de reportes históricos sigue siendo de solo lectura y
        # solo se muestra cuando un ticket anterior tiene reportes disponibles.
        self.report_button = QPushButton("Descargar reporte de ticket")
        self.report_button.clicked.connect(self._descargar_reporte)
        self.report_button.hide()
        acciones.addWidget(self.report_button)
        acciones.addStretch()
        layout.addLayout(acciones)

        archivos = QHBoxLayout()
        self.prepare_button = QPushButton("Preparar aceptación")
        self.prepare_button.setToolTip("Prepara una revisión local; no acepta ni modifica la propuesta en SUNAT.")
        self.prepare_button.clicked.connect(self._preparar_aceptacion)
        archivos.addWidget(self.prepare_button)
        self.review_button = QPushButton("Revisar preparación")
        self.review_button.clicked.connect(self._revisar_operacion)
        archivos.addWidget(self.review_button)
        self.validation_button = QPushButton("Ver validaciones")
        self.validation_button.clicked.connect(self._ver_validaciones)
        archivos.addWidget(self.validation_button)
        self.preview_button = QPushButton("Vista previa TXT")
        self.preview_button.clicked.connect(self._vista_previa)
        archivos.addWidget(self.preview_button)
        self.zip_button = QPushButton("Guardar ZIP para validar")
        self.zip_button.clicked.connect(self._descargar_zip)
        archivos.addWidget(self.zip_button)
        archivos.addStretch()
        layout.addLayout(archivos)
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

        self.scope = QLabel(f"La comparación usa los campos disponibles en {self._db_label}; no certifica la validez tributaria del comprobante.")
        self.scope.setWordWrap(True)
        self.scope.setTextFormat(Qt.TextFormat.PlainText)
        self.scope.setObjectName("muted")
        layout.addWidget(self.scope)
        decision_row = QHBoxLayout()
        self.decision_label = QLabel("Decisión de trabajo:")
        decision_row.addWidget(self.decision_label)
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
        self.preflight_button = QPushButton("Requisitos de preparación")
        self.preflight_button.clicked.connect(self._preflight)
        decision_row.addWidget(self.preflight_button)
        self.export_button = QPushButton("Exportar candidatos CSV")
        self.export_button.clicked.connect(self._exportar_candidatos)
        pages.insertWidget(1, self.export_button)
        self.consulta_button = QPushButton("Asignar cuenta")
        self.consulta_button.setObjectName("primary")
        self.consulta_button.clicked.connect(self._mostrar_consulta)
        pages.insertWidget(1, self.consulta_button)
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

    def _historial_path(self):
        if self.simulado:
            return ruta_historial(self.api.historial_dir, self.empresa_id, self.libro, self.periodo)
        return super()._historial_path()

    def _preparar_aceptacion(self):
        accion = self.decision.currentData() or "ACEPTAR"
        correlativo = 1
        if accion == "COMPLEMENTAR":
            correlativo, ok = QInputDialog.getInt(self, "Correlativo de complemento",
                "Indica el siguiente correlativo de archivo para este período (verifica los envíos anteriores):", 1, 1, 99)
            if not ok:
                return
        confirm = QMessageBox.question(self, f"Preparar {accion.lower()}",
            ("Se solicitará una propuesta ficticia y se registrará la revisión en SQLite temporal. "
             if self.simulado else "Se solicitará una nueva propuesta completa y se registrará la revisión en MySQL. ")
            + "No se realizará ningún envío tributario. ¿Continuar?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if confirm != QMessageBox.StandardButton.Yes:
            return
        self.ticket.clear()
        self._start(self.api.preparar_operacion_sire, (self.empresa_id, self.libro, self.periodo, accion, correlativo),
                    self._resultado_operacion, f"Solicitando una revisión nueva y registrando la operación en {self._db_label}...")

    def _resultado_operacion(self, result):
        self._finish()
        if (not isinstance(result, dict) or result.get("empresa_id") != self.empresa_id
                or result.get("libro") != self.libro or result.get("periodo") != self.periodo or not result.get("id")):
            self.message.setText("Respuesta de operación no reconocida o ajena a este período.")
            return
        if result.get("ticket_revision"):
            self.ticket.setText(result["ticket_revision"])
        self._op = {k: v for k, v in result.items() if k != "comparacion"}
        if result.get("comparacion"):
            self._show_comparison(result["comparacion"], "Revisión nueva de operación SIRE")
            self.decision.setCurrentIndex(self.decision.findData(result.get("accion", "ACEPTAR")))
        estado = result.get("estado", "")
        textos = {
            "REVISION_PENDIENTE": "Revisión preparada. Pulsa Revisar preparación hasta recuperar la propuesta.",
            "LISTO": "Revisa toda la comparación, incluidos los Solo Syscontable y las diferencias. La revisión vence a los 15 minutos de su creación.",
            "ARCHIVO_OBSERVADO": "El archivo tiene requisitos pendientes. Pulsa Ver validaciones, corrige los datos y prepara una nueva revisión.",
            "TICKET_RECIBIDO": "SUNAT entregó ticket de operación. Consulta su seguimiento; no implica presentación del libro.",
            "TERMINADO_VERIFICAR": "El ticket terminó. Verifica el resultado y el preliminar en SUNAT; no implica presentación.",
            "RESULTADO_INCIERTO": "Resultado incierto. No repitas el envío; verifica directamente en SUNAT.",
            "ENVIANDO": "Envío reservado. Si no hay ticket, verifica directamente en SUNAT antes de cualquier nueva decisión.",
        }
        mensaje = textos.get(estado, estado)
        if estado == "LISTO":
            mensaje += " Envío imposible en laboratorio." if self.simulado else " Lista para revisión local; envío bloqueado en esta rama."
        if result.get("archivo"):
            a = result["archivo"]
            mensaje += (f" ZIP: {a['cantidad']} comprobantes · Anexo {a['anexo']} · "
                        f"{a['campos']} campos. Valida el archivo fuera de Syscontable; no se enviará desde esta rama.")
            if result.get("accion") == "REEMPLAZAR":
                mensaje += f" Se excluirían {a['omitidos_sunat']} comprobantes exclusivos de SUNAT."
        if result.get("errores_archivo"):
            mensaje += f" Observaciones: {len(result['errores_archivo'])}."
        if result.get("ticket_operacion"):
            mensaje += f" Ticket de operación: {result['ticket_operacion']}."
        if result.get("descripcion_sunat"):
            mensaje += f" Estado SUNAT: {result['descripcion_sunat']}."
        if result.get("reportes"):
            mensaje += f" Reportes disponibles: {len(result['reportes'])}."
        self.message.setText(mensaje)
        self._buttons()

    def _revisar_operacion(self):
        if not self._op:
            return
        op = self._op
        fn = self.api.seguimiento_operacion_sire if op.get("ticket_operacion") else self.api.revisar_operacion_sire
        self._start(fn, (self.empresa_id, self.libro, self.periodo, op["id"]),
                    self._resultado_operacion, "Consultando operación registrada...")

    def _ejecutar_operacion(self):
        # También bloquea llamadas directas de clientes/automatizaciones antiguos.
        self.message.setText("Envíos bloqueados en esta rama. Solo consulta y preparación local SIRE.")

    def _ver_validaciones(self):
        op = self._op or {}
        errores = op.get("errores_archivo") or []
        a = op.get("archivo")
        if not errores and not a:
            return
        popup = QDialog(self)
        popup.setWindowTitle("Validación local del archivo SIRE")
        popup.resize(860, 430)
        layout = QVBoxLayout(popup)
        editor = QPlainTextEdit()
        editor.setReadOnly(True)
        editor.setPlainText("\n".join(errores) if errores else
            f"Archivo: {a['nombre']}\nAnexo: {a['anexo']} · {a['campos']} campos\n"
            f"Documentos: {a['cantidad']}\nSHA-256: {a['sha256']}\n"
            "Validación local completada. No acredita aceptación ni cumplimiento tributario. "
            "Para reemplazo, valida con PVSIRE.")
        layout.addWidget(editor)
        cerrar = QPushButton("Cerrar")
        cerrar.clicked.connect(popup.accept)
        layout.addWidget(cerrar)
        popup.exec()

    def _archivo_listo(self):
        op = self._op or {}
        return (not self._busy and self._comparison is not None and not self._recuperado
                and op.get("estado") == "LISTO" and bool(op.get("archivo"))
                and self.decision.currentData() == op.get("accion"))

    def _solicitar_archivo(self, callback):
        if not self._archivo_listo():
            return
        self._start(self.api.descargar_archivo_sire, (self.empresa_id, self.libro, self.periodo, self._op["id"]),
                    callback, "Verificando revisión y generando ZIP...", preserve=True)

    def _descargar_zip(self):
        self._solicitar_archivo(self._guardar_zip)

    def _vista_previa(self):
        self._solicitar_archivo(self._mostrar_vista_previa)

    def _guardar_bytes(self, nombre, contenido, extension):
        sugerido = str(Path(self.api.export_dir) / nombre) if self.simulado else nombre
        path, _ = QFileDialog.getSaveFileName(self, f"Guardar {extension} para validación externa",
                                              sugerido, f"{extension} (*.{extension.lower()})")
        if not path:
            return False
        guardar_archivo_exacto(path, nombre, contenido)
        return True

    def _mostrar_vista_previa(self, result):
        self._finish()
        try:
            a = self._op["archivo"]
            archivo = inspeccionar_archivo(result, a)
            dialog = SireArchivoPreview(archivo, a, self.simulado, self)
            if dialog.exec() == 2:
                if self._guardar_bytes(archivo.nombre_txt, archivo.txt_bytes, "TXT"):
                    self.message.setText("TXT guardado sin modificar los bytes. No se ha enviado a SUNAT.")
            else:
                self.message.setText("Vista previa verificada. No se ha enviado a SUNAT.")
        except (KeyError, ValueError, OSError, TypeError) as exc:
            self.message.setText(f"No se pudo abrir o guardar el TXT: {exc}")
        self._buttons()

    def _guardar_zip(self, result):
        self._finish()
        try:
            a = self._op["archivo"]
            archivo = inspeccionar_archivo(result, a)
            if self._guardar_bytes(archivo.nombre_zip, archivo.zip_bytes, "ZIP"):
                self._zip_descargado = a["sha256"]
                self.message.setText("ZIP guardado. Valida el contenido; no se ha cargado a SUNAT.")
        except (KeyError, ValueError, OSError, TypeError) as exc:
            self.message.setText(f"No se pudo guardar el archivo: {exc}")
        self._buttons()

    def _descargar_reporte(self):
        reportes = (self._op or {}).get("reportes") or []
        if not reportes:
            return
        nombres = [r["nombre"] for r in reportes]
        nombre, ok = QInputDialog.getItem(self, "Reportes SUNAT", "Selecciona el reporte:", nombres, 0, False)
        if ok:
            self._start(self.api.descargar_reporte_sire,
                (self.empresa_id, self.libro, self.periodo, self._op["id"], nombres.index(nombre)),
                self._guardar_reporte, "Descargando reporte del ticket...", preserve=True)

    def _guardar_reporte(self, result):
        self._finish()
        try:
            contenido = b64decode(result["archivo_b64"], validate=True)
            if result["nombre"] not in [r["nombre"] for r in self._op.get("reportes", [])]:
                raise ValueError("Reporte ajeno a la operación.")
            path, _ = QFileDialog.getSaveFileName(self, "Guardar reporte SUNAT", result["nombre"], "Todos los archivos (*)")
            if path:
                Path(path).write_bytes(contenido)
                self.message.setText("Reporte guardado. Revisa su contenido, no equivale a presentación.")
        except (KeyError, ValueError, OSError, TypeError) as exc:
            self.message.setText(f"No se pudo guardar el reporte: {exc}")

    def _listar_operaciones(self):
        self._start(self.api.listar_operaciones_sire, (self.empresa_id, self.libro, self.periodo),
                    self._elegir_operacion, f"Consultando historial de {self._db_label}...")

    def _elegir_operacion(self, rows):
        self._finish()
        if not isinstance(rows, list) or not rows:
            self.message.setText(f"Sin operaciones registradas en {self._db_label} para este período.")
            return
        popup = QDialog(self)
        popup.setWindowTitle(f"Operaciones SIRE registradas en {self._db_label}")
        popup.resize(1080, 460)
        layout = QVBoxLayout(popup)
        aviso = QLabel("Selecciona una operación para recuperar su revisión o consultar su ticket. "
                       "La bitácora no es una constancia tributaria.")
        aviso.setWordWrap(True)
        layout.addWidget(aviso)
        table = QTableWidget(len(rows), 5)
        table.setHorizontalHeaderLabels(["Fecha UTC", "Acción", "Estado", "Ticket revisión", "Ticket operación"])
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setStretchLastSection(True)
        for i, row in enumerate(rows):
            for j, k in enumerate(("fecha_creacion", "accion", "estado", "ticket_revision", "ticket_operacion")):
                table.setItem(i, j, QTableWidgetItem(str(row.get(k) or "—")))
        table.selectRow(0)
        layout.addWidget(table)
        buttons = QHBoxLayout()
        recuperar = QPushButton("Recuperar / consultar")
        eventos = QPushButton("Ver eventos")
        cerrar = QPushButton("Cerrar")
        buttons.addWidget(recuperar)
        buttons.addWidget(eventos)
        buttons.addStretch()
        buttons.addWidget(cerrar)
        layout.addLayout(buttons)
        recuperar.clicked.connect(popup.accept)
        eventos.clicked.connect(lambda: popup.done(2))
        cerrar.clicked.connect(popup.reject)
        result = popup.exec()
        idx = table.currentRow()
        if result not in (1, 2) or idx < 0:
            self.message.setText("Selecciona una operación para continuar.")
            return
        op = rows[idx]
        if result == 2:
            self._start(self.api.eventos_operacion_sire, (self.empresa_id, self.libro, self.periodo, op["id"]),
                        self._mostrar_eventos, "Consultando eventos de auditoría...")
        else:
            self._op = op
            self._revisar_operacion()

    def _mostrar_eventos(self, events):
        self._finish()
        popup = QDialog(self)
        popup.setWindowTitle("Auditoría de la operación")
        popup.resize(700, 400)
        layout = QVBoxLayout(popup)
        table = QTableWidget(len(events), 3)
        table.setHorizontalHeaderLabels(["Fecha UTC", "Estado", "Código SUNAT"])
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setStretchLastSection(True)
        for i, event in enumerate(events):
            for j, field in enumerate(("fecha_utc", "estado", "codigo_sunat")):
                table.setItem(i, j, QTableWidgetItem(str(event.get(field) or "—")))
        layout.addWidget(table)
        close = QPushButton("Cerrar")
        close.clicked.connect(popup.accept)
        layout.addWidget(close)
        popup.exec()
        self.message.setText("Eventos de auditoría consultados.")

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
        self.file_button.setEnabled(not self._busy and not self.simulado)
        self.resume_button.setEnabled(not self._busy and not self.simulado)
        self.history_button.setEnabled(not self._busy)
        self.operations_button.setEnabled(not self._busy)
        self.prepare_button.setEnabled(not self._busy)
        self.review_button.setEnabled(not self._busy and bool(self._op))
        op = self._op or {}
        self.review_button.setText("Consultar ticket de operación" if op.get("ticket_operacion") else "Revisar preparación")
        accion = self.decision.currentData() or "ACEPTAR"
        self.prepare_button.setText({"ACEPTAR":"Preparar aceptación", "COMPLEMENTAR":"Preparar complemento",
                                     "REEMPLAZAR":"Preparar reemplazo"}[accion])
        self.validation_button.setEnabled(not self._busy and bool(op.get("archivo") or op.get("errores_archivo")))
        self.preview_button.setEnabled(self._archivo_listo())
        self.zip_button.setEnabled(self._archivo_listo())
        reporte_disponible = (not self.simulado and bool(op.get("ticket_operacion")) and
                            op.get("estado") == "TERMINADO_VERIFICAR" and bool(op.get("reportes")))
        self.report_button.setVisible(reporte_disponible)
        self.report_button.setEnabled(not self._busy and reporte_disponible)
        self.filter.setEnabled(ready)
        self.decision.setEnabled(ready)
        self.save_button.setEnabled(ready and not self.simulado and bool(self.decision.currentData()))
        self.preflight_button.setEnabled(ready and bool(self.decision.currentData()))
        self.export_button.setEnabled(ready and not self.simulado and self.decision.currentData() in ("COMPLEMENTAR", "REEMPLAZAR") and not self._recuperado)
        self.detail_button.setEnabled(ready and self.table.currentRow() >= 0 and self.table.rowCount() > 0)
        self.close_button.setEnabled(not self._busy)
        self.previous.setEnabled(ready and self._page > 0)
        self.next.setEnabled(ready and (self._page + 1) * POR_PAGINA < len(self._filtered))
        # Mostrar acciones de preparación y exportación únicamente en su contexto.
        self.consulta_button.setVisible(self._comparison is not None and not self.simulado and not self._recuperado)
        self.consulta_button.setEnabled(ready and not self.simulado and not self._recuperado)
        self.review_button.setVisible(bool(op))
        self.validation_button.setVisible(bool(op.get("archivo") or op.get("errores_archivo")))
        archivo_disponible = bool(self._comparison is not None and not self._recuperado
                                  and op.get("archivo") and op.get("estado") == "LISTO"
                                  and self.decision.currentData() == op.get("accion"))
        self.preview_button.setVisible(archivo_disponible)
        self.zip_button.setVisible(archivo_disponible)
        decision = self.decision.currentData()
        self.save_button.setVisible(self._comparison is not None and not self.simulado and bool(decision))
        self.preflight_button.setVisible(self._comparison is not None and bool(decision))
        self.export_button.setVisible(self._comparison is not None and not self.simulado and decision in ("COMPLEMENTAR", "REEMPLAZAR") and not self._recuperado)
        self.detail_button.setVisible(self.table.rowCount() > 0)
        self.previous.setVisible(len(self._filtered) > POR_PAGINA)
        self.next.setVisible(len(self._filtered) > POR_PAGINA)
        if self.seleccionar_cpe:
            self.modo_cpe()

    def _clear(self):
        self._comparison = None
        self._recuperado = False
        self._op = None
        self._zip_descargado = None
        self._source = ""
        self._original = None
        self._consulta_cache = None
        self._nombre_original = "registro.txt"
        self._pending_file = None
        self._filtered = []
        self._page = 0
        self.table.setRowCount(0)
        self.filter.setCurrentIndex(0)
        self.decision.setCurrentIndex(0)
        self.summary.setText("Sin comparación")
        self.page_label.setText("0 registros")
        self.scope.setText(f"La comparación usa campos disponibles en {self._db_label}; no certifica validez tributaria.")
        self._buttons()

    def _start(self, fn, args, callback, message, preserve=False):
        if self._busy:
            return
        if not preserve:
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
        self._pending_file = None
        self._finish()
        self.message.setText(f"No se pudo completar: {message}")
        self._anotar("Revisión de propuesta", "Error", self.ticket.text().strip())

    def _request_ticket(self):
        self.ticket.clear()
        self._start(self.api.solicitar_propuesta_sire, (self.empresa_id, self.libro, self.periodo),
                    self._ticket_created, "Solicitando propuesta ficticia..." if self.simulado else "Solicitando la descarga de propuesta a SUNAT...")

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
        self._anotar("Solicitar propuesta", "Ticket generado", ticket)

    def _consult_ticket(self):
        ticket = self.ticket.text().strip()
        self._start(self.api.consultar_propuesta_sire, (self.empresa_id, self.libro, self.periodo, ticket),
                    self._ticket_result, "Consultando ticket y descargando la propuesta si está lista...")

    def _ticket_result(self, result):
        self._finish()
        if not isinstance(result, dict) or result.get("ticket") != self.ticket.text().strip():
            self.message.setText("Respuesta de ticket no reconocida.")
            return
        if result.get("listo") is not True:
            self.message.setText(f"Ticket {result.get('ticket', '')}: {result.get('estado', 'sin estado')}. "
                                 "Puedes consultar nuevamente sin generar otro ticket.")
            self._anotar("Consultar propuesta", "Ticket no terminado", self.ticket.text().strip())
            return
        self._show_comparison(result.get("comparacion"), f"Ticket SUNAT {result.get('ticket', '')}")
        if self._comparison is not None:
            if result.get("archivo_b64") is not None:
                try:
                    self._original = _original_desde_respuesta(result)
                    self._nombre_original = f"{self.libro.upper()}_{self.periodo}_propuesta.txt"
                except (ValueError, TypeError):
                    self.message.setText(self.message.text() + " El archivo original no está disponible; puedes exportar los campos comparados.")
            self._anotar("Consultar propuesta", "Comparación completada", self.ticket.text().strip())
            self.message.setText("Descarga lista. Selecciona los comprobantes para CPE." if self.seleccionar_cpe else
                                 self.message.text() + " Pulsa Asignar cuenta para clasificar los comprobantes y continuar a contabilización.")
            if self.abrir_al_terminar and self.seleccionar_cpe and not self.simulado:
                self._mostrar_consulta()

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
                    self._file_result, "Leyendo el archivo y comparando con MySQL...")
        self._pending_file = data

    def _file_result(self, result):
        data, self._pending_file = self._pending_file, None
        self._finish()
        self._show_comparison(result, f"Archivo seleccionado: {self._filename}")
        if self._comparison is not None:
            self._original = data
            self._nombre_original = self._filename
            self._anotar("Abrir propuesta", "Comparación completada")

    def _open_draft(self):
        path, _ = QFileDialog.getOpenFileName(self, "Abrir borrador local", "", "Borrador JSON (*.json)")
        if not path:
            return
        # Validar identidad actual a través de la API y abrir el archivo en
        # el trabajador. No importar los candidatos ni escribir en MySQL.
        self.ticket.clear()
        self._start(self._load_draft, (path,), self._draft_result, "Verificando el borrador y la empresa activa...")

    def _load_draft(self, path):
        empresa = self.api.obtener_empresa(self.empresa_id)
        return leer_borrador(path, empresa, self.empresa_id, self.libro, self.periodo)

    def _draft_result(self, result):
        self._finish()
        self._show_comparison(result["comparacion"], result["fuente"])
        if self._comparison is None:
            return
        self._recuperado = True
        self._buttons()
        self.decision.setCurrentIndex(self.decision.findData(result["decision"]))
        self.message.setText(f"Borrador recuperado. Comparación guardada el {result['comparacion']['fecha_comparacion_utc']}. "
                             "Es una instantánea; vuelve a consultar SUNAT y MySQL antes de decidir.")
        self.scope.setText(self.scope.text() + " Los importes recuperados no se han actualizado.")
        self._anotar("Abrir borrador", "Restaurado sin envío", decision=result["decision"])

    def _show_comparison(self, result, source):
        if (not isinstance(result, dict) or not isinstance(result.get("filas"), list)
                or result.get("empresa_id") != self.empresa_id
                or result.get("libro") != self.libro or result.get("periodo") != self.periodo):
            self.message.setText("La API devolvió una comparación que no corresponde a esta sesión.")
            return
        self._original = None
        self._consulta_cache = None
        self._nombre_original = "registro.txt"
        self._comparison, self._source = dict(result), source
        self._comparison.setdefault("fecha_comparacion_utc", datetime.now(timezone.utc).isoformat())
        self.message.setText(f"{source} · RUC {result['ruc']}. Comparación completada. Doble clic sobre una fila para ver sus datos.")
        conteos = result["conteos"]
        self.summary.setText(" · ".join(f"{ESTADOS[k][0]}: {conteos.get(k, 0)}" for k in ESTADOS))
        self.scope.setText(result["criterio_local"] + " Coincide solo en identidad, fecha, moneda, base, IGV y total. Verifica que el ticket/archivo no tenga filtros.")
        self._filter_rows()

    def modo_cpe(self):
        if self.windowTitle() != "Descargar comprobantes para CPE":
            self.setMinimumSize(760, 280)
            self.resize(980, 300)
        self.setWindowTitle("Descargar comprobantes para CPE")
        self.request_button.setText("Solicitar descarga")
        self.check_button.setText("Consultar ticket")
        self.consulta_button.setText("Seleccionar comprobantes para CPE")
        for w in (self.file_button, self.resume_button, self.history_button, self.operations_button,
                  self.prepare_button, self.review_button, self.validation_button, self.preview_button,
                  self.zip_button, self.report_button, self.decision_label, self.decision, self.save_button, self.preflight_button,
                  self.export_button, self.decision_message, self.table, self.summary, self.filter,
                  self.scope, self.detail_button, self.previous, self.next, self.page_label):
            w.hide()

    def _mostrar_consulta(self):
        if self._busy or self._comparison is None or self._recuperado or self.simulado:
            return
        try:
            if self._consulta_cache is None:
                self._consulta_cache = preparar_consulta(self.libro, self.periodo, self._comparison["ruc"],
                    "PROPUESTA NO PRESENTADA", self.ticket.text().strip(), self._original,
                    self._nombre_original, self._comparison)
            consulta = self._consulta_cache
        except (ValueError, OSError) as exc:
            self.message.setText(f"No se pudo abrir el detalle de la propuesta: {exc}")
            return
        if self.seleccionar_cpe:
            result = SireCpeDialog(consulta, self, self.seleccionar_cpe).exec()
        else:
            result = SireConsultaDialog(consulta, self, api=self.api, empresa_id=self.empresa_id, modo_asignacion=True).exec()
        if self.seleccionar_cpe and result == QDialog.DialogCode.Accepted:
            self.accept()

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
        locales = fila["local"]
        if (len(locales) == 1 and not self._recuperado and locales[0].get("estado") in ("REGISTRADO", "OBSERVADO")
                and locales[0].get("id") is not None):
            asignar = QPushButton(f"Asignar período tributario {self.periodo} al comprobante local")
            asignar.clicked.connect(lambda: popup.done(2))
            layout.addWidget(asignar)
            perfil = QPushButton("Configurar datos SIRE del comprobante local")
            perfil.clicked.connect(lambda: popup.done(3))
            layout.addWidget(perfil)
        close = QPushButton("Cerrar")
        close.clicked.connect(popup.accept)
        layout.addWidget(close)
        resultado = popup.exec()
        if resultado == 3:
            self._configurar_perfil(locales[0])
        elif resultado == 2:
            seleccionado = locales[0]
            if QMessageBox.question(self, "Asignar período tributario",
                    f"¿Asignar {self.periodo} al comprobante local {seleccionado['serie']}-{seleccionado['numero']}? "
                    f"Se modificará {self._db_label}, no SUNAT. Vuelve a comparar después.",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
                self._start(self.api.asignar_periodo_comprobante, (self.empresa_id, seleccionado["id"], self.periodo),
                            self._periodo_asignado, f"Guardando período tributario en {self._db_label}...")

    def _configurar_perfil(self, seleccionado):
        opciones = ["FISICO", "ELECTRONICO"]
        actual = seleccionado.get("datos_sire") or {}
        forma, ok = QInputDialog.getItem(self, "Datos SIRE", "Forma de emisión autorizada:",
            opciones, opciones.index(actual["forma_emision"]) if actual.get("forma_emision") in opciones else 0, False)
        if not ok:
            return
        datos = {"forma_emision": forma, "confirmado": True}
        if self.libro == "rce":
            destinos = ["DG - Gravadas/exportación", "DGNG - Mixtas", "DNG - No gravadas"]
            destino, ok = QInputDialog.getItem(self, "Datos SIRE", "Destino de toda la base e IGV de la compra:", destinos, 0, False)
            if not ok:
                return
            clasificaciones = ["NO_APLICA - No obligado", "1 - Mercadería, insumos y envases",
                "2 - Activo fijo", "3 - Otros activos", "4 - Gastos específicos del anexo", "5 - Otros gastos"]
            clasificacion, ok = QInputDialog.getItem(self, "Datos SIRE", "Clasificación de bienes y servicios:", clasificaciones, 0, False)
            if not ok:
                return
            datos.update(destino_rce=destino.split(" - ")[0], clasificacion_rce=clasificacion.split(" - ")[0])
        respuesta = QMessageBox.question(self, "Confirmar perfil tributario",
            "Confirma que es un documento individual válido, no anulado ni dado de baja, con importes "
            "completos en PEN, operación ordinaria domiciliada, sin exportación, ISC, bolsas, IVAP, "
            "descuentos separados, atribución, detracciones, beneficios ni otros tratamientos especiales. "
            "En compras, confirma que el destino y la clasificación son correctos y no hay importes que repartir. "
            f"Solo guarda estos datos en {self._db_label}; no envía a SUNAT.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if respuesta == QMessageBox.StandardButton.Yes:
            self._start(self.api.guardar_datos_sire, (self.empresa_id, seleccionado["id"], datos),
                        self._perfil_guardado, "Guardando perfil SIRE...")

    def _perfil_guardado(self, result):
        self._finish()
        self.message.setText("Datos SIRE guardados en SQLite de prueba. Vuelve a consultar y preparar la operación." if self.simulado else "Datos SIRE guardados en MySQL. Vuelve a consultar y preparar la operación.")

    def _periodo_asignado(self, result):
        self._finish()
        self.message.setText("Período tributario actualizado. Vuelve a consultar la propuesta para actualizar la comparación.")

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

    def _exportar_candidatos(self):
        decision = self.decision.currentData()
        if not self._comparison or self._recuperado or decision not in ("COMPLEMENTAR", "REEMPLAZAR"):
            return
        path, _ = QFileDialog.getSaveFileName(self, "Exportar candidatos para revisión (no es carga SUNAT)",
            f"SIRE_{self.libro.upper()}_{self.periodo}_{decision}_REVISION.csv", "CSV (*.csv)")
        if not path:
            return
        try:
            cantidad = exportar_revision_csv(path, self._comparison, decision)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Exportación", str(exc))
            return
        self.message.setText(f"{cantidad} candidatos exportados para completar y revisar campos del anexo. "
                             "No es un archivo de carga SUNAT.")
        self._anotar("Exportar candidatos", "CSV de revisión, sin envío", decision=decision)

    def _preflight(self):
        if not self._comparison or not self.decision.currentData():
            return
        decision = self.decision.currentData()
        pendientes = verificar_preparacion(self._comparison, decision, self._recuperado)
        mensaje = "\n".join(f"• {p}" for p in pendientes)
        QMessageBox.information(self, "Requisitos de operación SIRE",
            f"{self.libro.upper()} / {self.periodo} · {decision}\n\n"
            f"{mensaje}\n\nPrepara una nueva revisión en {self.operations_button.text()}. Para complementación o reemplazo, completa el perfil SIRE, genera el ZIP y valida externamente. No se ha enviado nada.")
        self._anotar("Requisitos de preparación", "Envío bloqueado", decision=decision)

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
            guardar_borrador(path, result)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Borrador local", f"No se pudo guardar: {exc}")
            return
        self.message.setText("Borrador guardado localmente. No se envió ninguna decisión a SUNAT.")
        self._anotar("Guardar borrador", "Guardado sin envío", self.ticket.text().strip(), decision)

class SireRegistroDialog(QDialog, _HistorialLocal):
    """La descarga del libro presentado es independiente de la propuesta."""

    def __init__(self, api, empresa_id, libro, periodo, parent=None):
        super().__init__(parent)
        self.api, self.empresa_id, self.libro, self.periodo = api, empresa_id, libro, periodo
        self._busy = False
        self._task = None
        self.seleccionar_cpe = None
        self.abrir_al_terminar = False
        self._archivo = None
        self._consulta_cache = None
        self._ruc = ""
        self._extension = "zip"
        self.setWindowTitle(f"Registro presentado {libro.upper()} · {periodo}")
        self.resize(1030, 300)
        layout = QVBoxLayout(self)
        title = QLabel(f"Registro presentado {libro.upper()} · {periodo[:4]} / {periodo[4:]}")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        note = QLabel("SUNAT informa que este período ya está presentado. Solo consulta y descarga del registro existente.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.message = QLabel("Solicita el archivo del registro presentado. La consulta no modifica SUNAT ni MySQL.")
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        controls = QHBoxLayout()
        self.moneda = QComboBox()
        self.moneda.addItem("PEN · soles", "PEN")
        self.moneda.addItem("USD · dólares", "USD")
        if libro == "rce":
            controles_moneda = QHBoxLayout()
            controles_moneda.addWidget(QLabel("Moneda solicitada:"))
            controles_moneda.addWidget(self.moneda, 1)
            layout.addLayout(controles_moneda)
            self.message.setText("RCE: selecciona la moneda solicitada. Verifica el contenido del ZIP al descargarlo.")
            self.moneda.currentIndexChanged.connect(self._moneda_changed)
        else:
            self.moneda.hide()
        self.request_button = QPushButton(f"Solicitar registro {libro.upper()}")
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
        self.consulta_button = QPushButton("Asignar cuenta")
        self.consulta_button.setObjectName("primary")
        self.consulta_button.clicked.connect(self._mostrar_consulta)
        controls.addWidget(self.consulta_button)
        layout.addLayout(controls)
        self.history_button = QPushButton("Historial local")
        self.history_button.clicked.connect(self._mostrar_historial)
        layout.addWidget(self.history_button)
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
        self.moneda.setEnabled(not self._busy)
        self.history_button.setEnabled(not self._busy)
        self.request_button.setEnabled(not self._busy)
        self.ticket.setEnabled(not self._busy)
        self.check_button.setEnabled(not self._busy and self.ticket.text().strip().isascii()
                                     and self.ticket.text().strip().isdigit()
                                     and 10 <= len(self.ticket.text().strip()) <= 20)
        disponible = self._archivo is not None
        self.save_button.setEnabled(not self._busy and disponible)
        self.save_button.setVisible(disponible)
        self.consulta_button.setVisible(disponible)
        self.consulta_button.setEnabled(not self._busy and disponible)
        self.save_button.setText("Guardar ZIP original" if self._extension == "zip" else "Guardar TXT original")
        if self.seleccionar_cpe:
            self.modo_cpe()

    def _moneda_changed(self, *_):
        self.ticket.clear()
        self._archivo = None
        self._consulta_cache = None
        self.message.setText("Moneda cambiada. Solicita un nuevo ticket o ingresa uno existente.")
        self._buttons()

    def _ticket_edited(self, *_):
        self._archivo = None
        self._consulta_cache = None
        self._ruc = ""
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
        self._consulta_cache = None
        self._ruc = ""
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
        self._anotar("Descarga de registro", "Error", self.ticket.text().strip())

    def _request_ticket(self):
        self.ticket.clear()
        if self.libro == "rvie":
            fn, args = self.api.solicitar_registro_rvie, (self.empresa_id, self.periodo)
        else:
            fn, args = self.api.solicitar_registro_rce, (self.empresa_id, self.periodo, self.moneda.currentData())
        self._start(fn, args, self._ticket_created, "Solicitando el registro presentado a SUNAT...")

    def _ticket_created(self, result):
        self._finish()
        ticket = str(result.get("ticket", "")) if isinstance(result, dict) else ""
        if not (ticket.isascii() and ticket.isdigit() and 10 <= len(ticket) <= 20):
            self.message.setText("SUNAT no devolvió un ticket reconocible.")
            return
        self.ticket.setText(ticket)
        self.message.setText(f"Ticket {ticket} generado. Pulsa Consultar ticket para verificar si está listo.")
        self._anotar("Solicitar registro", "Ticket generado", ticket)

    def _consult_ticket(self):
        fn = self.api.consultar_registro_rvie if self.libro == "rvie" else self.api.consultar_registro_rce
        self._start(fn, (self.empresa_id, self.periodo, self.ticket.text().strip()),
                    self._ticket_result, "Consultando ticket del registro presentado...")

    def _ticket_result(self, result):
        self._finish()
        if not isinstance(result, dict) or result.get("ticket") != self.ticket.text().strip():
            self.message.setText("Respuesta de ticket no reconocida.")
            return
        if result.get("listo") is not True:
            self.message.setText(f"Ticket {result['ticket']}: {result.get('estado', 'sin estado')}. Consulta nuevamente sin generar otro ticket.")
            self._anotar("Consultar registro", "Ticket no terminado", self.ticket.text().strip())
            return
        if (result.get("empresa_id") != self.empresa_id or result.get("periodo") != self.periodo
                or result.get("libro", "rvie") != self.libro):
            self.message.setText("El archivo no corresponde a la empresa o al período seleccionado.")
            return
        try:
            data = _original_desde_respuesta(result)
        except (KeyError, ValueError, TypeError):
            self.message.setText("SUNAT no devolvió un archivo TXT/ZIP reconocible.")
            return
        self._archivo = data
        self._consulta_cache = None
        self._ruc = str(result.get("ruc") or "")
        self._extension = "zip" if is_zipfile(BytesIO(data)) else "txt"
        self.message.setText("Descarga lista. Selecciona los comprobantes para CPE." if self.seleccionar_cpe else
                             "Registro listo. Pulsa Asignar cuenta para clasificar los comprobantes y continuar a contabilización.")
        self._anotar("Consultar registro", "Archivo recibido", self.ticket.text().strip())
        self._buttons()
        if self.abrir_al_terminar and self.seleccionar_cpe:
            self._mostrar_consulta()

    def modo_cpe(self):
        self.setWindowTitle("Descargar registro presentado para CPE")
        self.request_button.setText("Solicitar descarga")
        if self.libro == "rce":
            self.moneda.setEnabled(False)
        self.consulta_button.setText("Seleccionar comprobantes para CPE")
        self.save_button.hide()
        self.history_button.hide()

    def _mostrar_consulta(self):
        if self._busy or self._archivo is None:
            return
        try:
            if self._consulta_cache is None:
                self._consulta_cache = preparar_consulta(self.libro, self.periodo, self._ruc, "REGISTRO PRESENTADO",
                    self.ticket.text().strip(), self._archivo, f"{self.libro.upper()}_{self.periodo}_registro.txt")
            consulta = self._consulta_cache
        except (ValueError, OSError) as exc:
            self.message.setText(f"No se pudo abrir el detalle del registro: {exc}")
            return
        if self.seleccionar_cpe and self.libro == "rce" and self.moneda.currentData() != "PEN":
            self.message.setText("Para CPE solicita un registro RCE en PEN; no se convertirán importes.")
            return
        if self.seleccionar_cpe:
            result = SireCpeDialog(consulta, self, self.seleccionar_cpe).exec()
        else:
            result = SireConsultaDialog(consulta, self, mostrar_zip=False, api=self.api, empresa_id=self.empresa_id,
                               permitir_importar=self.libro != "rce" or self.moneda.currentData() == "PEN",
                               modo_asignacion=True).exec()
        if self.seleccionar_cpe and result == QDialog.DialogCode.Accepted:
            self.accept()

    def _save(self):
        if self._archivo is None or self._busy:
            return
        path, _ = QFileDialog.getSaveFileName(self, f"Guardar registro {self.libro.upper()} presentado",
            f"{self.libro.upper()}_{self.periodo}_{self.ticket.text().strip()}.{self._extension}",
            f"{self._extension.upper()} (*.{self._extension})")
        if not path:
            return
        try:
            Path(path).write_bytes(self._archivo)
        except OSError as exc:
            QMessageBox.warning(self, "Descarga del registro", f"No se pudo guardar: {exc}")
            return
        self.message.setText("Archivo original guardado. Sin cambios en SUNAT ni MySQL.")
        self._anotar("Guardar registro", "Archivo guardado", self.ticket.text().strip())
