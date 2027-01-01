"""Vista de los comprobantes recuperados de SUNAT y exportación local."""
from io import BytesIO
from pathlib import Path
from zipfile import is_zipfile

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, Signal, Slot
from PySide6.QtGui import QColor
from html import escape
from desktop.app.ui.theme import REVIEW_BG, REVIEW_TEXT
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QFileDialog, QHBoxLayout,
                               QLabel, QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QLineEdit, QMessageBox, QDialogButtonBox, QCheckBox)

from desktop.app.services.sire_descarga import (CAMPOS, ENCABEZADOS, guardar_excel, guardar_txts,
                                                resumen_totales)

from backend.app.core.cuentas_contables import identidades_elegibles, identidad_documento, documento_desde_identidad
from desktop.app.services.sunat_api_client import SunatApiError
from desktop.app.services.sire_conceptos import analizar_xml_archivos, aplicar_conceptos, estado_concepto
from desktop.app.views.plan_contable_view import abrir_plan_contable
from desktop.app.views.sire_import_dialog import SireImportDialog

POR_PAGINA = 150

# El índice de las columnas del archivo no cambia al añadir controles a la vista.
COL_CUENTA = 1 + CAMPOS.index("cuenta_contable")
COL_CONCEPTO = 1 + CAMPOS.index("concepto")


class _SeleccionPeriodo(QCheckBox):
    """La marca parcial es informativa: al pulsarla se selecciona todo."""

    def nextCheckState(self):
        self.setCheckState(Qt.CheckState.Unchecked if self.checkState() == Qt.CheckState.Checked
                           else Qt.CheckState.Checked)



class _ElegirCuenta(QDialog):
    def __init__(self, parent, cuentas, cantidad, anterior=None):
        super().__init__(parent)
        self.setWindowTitle("Asignar cuenta contable")
        self.resize(560, 230)
        self.cuentas = cuentas
        layout = QVBoxLayout(self)
        info = QLabel(f"{cantidad} comprobante(s) seleccionado(s). Solo se modifica la clasificación local.")
        info.setWordWrap(True)
        layout.addWidget(info)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar cuenta por código o nombre")
        layout.addWidget(self.search)
        self.combo = QComboBox()
        self.combo.setMinimumContentsLength(25)
        layout.addWidget(self.combo)
        self.actions = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        self.actions.button(QDialogButtonBox.StandardButton.Save).setText("Guardar cuenta")
        self.actions.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        self.actions.accepted.connect(self.accept)
        self.actions.rejected.connect(self.reject)
        layout.addWidget(self.actions)
        self.search.textChanged.connect(self._filter)
        self.combo.currentIndexChanged.connect(self._selection)
        self._filter()
        if anterior:
            i = self.combo.findData(anterior)
            if i >= 0:
                self.combo.setCurrentIndex(i)

    def _filter(self, *_):
        q = self.search.text().strip().casefold()
        self.combo.clear()
        if not q:
            self.combo.addItem("Sin cuenta (quitar clasificación)", "")
        for c in self.cuentas:
            if c["activa"] and c["imputable"] and q in (c["codigo"] + " " + c["nombre"]).casefold():
                self.combo.addItem(c["codigo"] + " · " + c["nombre"], c["codigo"])
        # No seleccionar automáticamente la primera opción si hay varias cuentas.
        self.combo.setCurrentIndex(-1)
        self.actions.button(QDialogButtonBox.StandardButton.Save).setEnabled(False)

    def _selection(self, *_):
        self.actions.button(QDialogButtonBox.StandardButton.Save).setEnabled(self.combo.currentIndex() >= 0)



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


class _XmlSignals(QObject):
    terminado = Signal(object, str)


class _XmlTask(QRunnable):
    def __init__(self, rutas, consulta):
        super().__init__()
        self.rutas, self.consulta = rutas, consulta
        self.signals = _XmlSignals()

    def run(self):
        try:
            resultado = analizar_xml_archivos(self.consulta, self.rutas)
        except (OSError, ValueError) as exc:
            self.signals.terminado.emit(None, str(exc))
        except Exception:
            self.signals.terminado.emit(None, "No se pudo procesar la carga XML.")
        else:
            self.signals.terminado.emit(resultado, "")


class SireConsultaDialog(QDialog):
    def __init__(self, consulta, parent=None, *, mostrar_zip=True, api=None, empresa_id=None, permitir_importar=True, modo_asignacion=False):
        super().__init__(parent)
        self.consulta = consulta
        self.api, self.empresa_id = api, empresa_id
        self._catalogo = []
        self._cuentas_cargadas = False
        self._identidades = identidades_elegibles(consulta.libro, consulta.documentos or [])
        self._task = None
        self._page = 0
        self._seleccion = set()
        self._centrar_al_mostrar = modo_asignacion
        self.setWindowTitle(("Asignar cuentas · " if modo_asignacion else "") +
                            f"{consulta.libro.upper()} · {consulta.periodo} · {consulta.origen}")
        self.resize(1250, 660)
        self.setMinimumSize(760, 480)
        layout = QVBoxLayout(self)
        title = QLabel(("Asignar cuentas · " if modo_asignacion else "") +
                       f"{consulta.libro.upper()} · {consulta.periodo[:4]}/{consulta.periodo[4:]} · {consulta.origen}")
        title.setWordWrap(True)
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        info = QLabel(f"RUC: {consulta.ruc or 'no informado'}" + (f" · Ticket: {consulta.ticket or 'archivo local'}" if consulta.origen != "COMPROBANTES LOCALES" else ""))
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
        seleccion = QHBoxLayout()
        self.seleccionar_todos = _SeleccionPeriodo("Seleccionar todos los comprobantes del período")
        self.seleccionar_todos.setTristate(True)
        self.seleccionar_todos.clicked.connect(self._marcar_todos)
        seleccion.addWidget(self.seleccionar_todos)
        self.seleccion_info = QLabel()
        seleccion.addWidget(self.seleccion_info)
        seleccion.addStretch()
        layout.addLayout(seleccion)
        xml_row = QHBoxLayout()
        self.xml_info = QLabel()
        self.xml_info.setWordWrap(True)
        self.xml_info.setTextFormat(Qt.TextFormat.PlainText)
        xml_row.addWidget(self.xml_info, 1)
        self.xml_button = QPushButton("Cargar XML de comprobantes")
        self.xml_button.setObjectName("primary")
        self.xml_button.setToolTip("Selecciona archivos XML o ZIP de tus comprobantes. No se descargan automáticamente de SUNAT.")
        self.xml_button.clicked.connect(self._cargar_xml)
        xml_row.addWidget(self.xml_button)
        layout.addLayout(xml_row)
        self.table = QTableWidget()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.itemChanged.connect(self._marcar_fila)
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
        self.message = QLabel("Concepto muestra las descripciones de ítems del XML asociado. Carga uno o varios XML/ZIP si faltan conceptos.")
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        cuentas = QHBoxLayout()
        self.plan_button = QPushButton("Abrir plan contable")
        self.plan_button.clicked.connect(self._plan)
        self.recargar_cuentas = QPushButton("Actualizar cuentas")
        self.recargar_cuentas.clicked.connect(self._cargar_cuentas)
        self.asignar_button = QPushButton("Asignar cuenta a seleccionados")
        self.asignar_button.clicked.connect(self._asignar_seleccion)
        self.asignar_todos = QPushButton("Asignación masiva de cuenta")
        self.asignar_todos.clicked.connect(self._asignar_periodo)
        for button in (self.plan_button, self.recargar_cuentas, self.asignar_button, self.asignar_todos):
            button.setVisible(bool(self.api is not None and self.empresa_id is not None and consulta.documentos))
            cuentas.addWidget(button)
        cuentas.addStretch()
        layout.addLayout(cuentas)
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
        self.import_button = QPushButton("Importar a " + ("ventas" if consulta.libro == "rvie" else "compras"))
        self.import_button.clicked.connect(self._importar)
        self.import_button.setVisible(bool(permitir_importar and self.api is not None and self.empresa_id is not None
                                          and consulta.paquete and consulta.documentos
                                          and consulta.origen in ("PROPUESTA NO PRESENTADA", "REGISTRO PRESENTADO")))
        controls.addWidget(self.import_button)
        self.contabilizar_button = QPushButton("Contabilizar")
        self.contabilizar_button.setObjectName("primary")
        self.contabilizar_button.clicked.connect(self._contabilizar)
        self._puede_contabilizar = bool(permitir_importar and self.api is not None
            and self.empresa_id is not None and consulta.paquete and consulta.documentos
            and consulta.origen in ("PROPUESTA NO PRESENTADA", "REGISTRO PRESENTADO"))
        self.contabilizar_button.setVisible(self._puede_contabilizar)
        controls.addWidget(self.contabilizar_button)
        controls.addStretch()
        self.close_button = QPushButton("Cerrar")
        self.close_button.clicked.connect(self.reject)
        controls.addWidget(self.close_button)
        layout.addLayout(controls)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self._render()
        if self.api is not None and self.empresa_id is not None and consulta.documentos:
            self._cargar_cuentas()

    def _contabilizar(self):
        if self._task or not self._puede_contabilizar or not self._cuentas_cargadas:
            return
        from desktop.app.views.libro_diario_view import DiarioPrepararDialog
        importacion = SireImportDialog(self.consulta, self.api, self.empresa_id, self, contabilizar=True,
                                       seleccion_previa=self._seleccion_importacion())
        if importacion.exec() != QDialog.DialogCode.Accepted or not importacion.comprobante_ids:
            return
        diario = DiarioPrepararDialog(self.empresa_id, self.consulta.periodo, self.api, self,
                                       libro_fijo=self.consulta.libro, comprobante_ids=importacion.comprobante_ids)
        diario.exec()
        if diario.registrados:
            self.message.setText(f"{diario.registrados} asiento(s) registrados en el Libro Diario del período "
                                 f"{self.consulta.periodo}. Sin cambios en SUNAT.")
            QMessageBox.information(self, "Contabilización completada", self.message.text())
        else:
            self.message.setText("No se registraron nuevos asientos. Los comprobantes importados permanecen disponibles.")

    def _importar(self):
        if self._task:
            return
        dialog = SireImportDialog(self.consulta, self.api, self.empresa_id, self,
                                  seleccion_previa=self._seleccion_importacion())
        dialog.exec()
        if dialog.importados:
            self.message.setText(f"{dialog.importados} comprobante(s) guardados. Revisa Comprobantes. Sin cambios en SUNAT.")

    def _aplicar_cuentas(self, result):
        c = self.consulta
        if (not isinstance(result, dict) or result.get("ruc") != c.ruc
                or result.get("periodo") != c.periodo or result.get("libro") != c.libro
                or not isinstance(result.get("cuentas"), list) or not isinstance(result.get("clasificaciones"), list)):
            raise ValueError("La respuesta no corresponde a la consulta actual.")
        mapa = {identidad_documento(c.libro, d): d["cuenta"] for d in result["clasificaciones"]}
        self._catalogo = result["cuentas"]
        for key, d in zip(self._identidades, c.documentos):
            d["cuenta_contable"] = mapa.get(key, "") if key is not None else ""
        self._cuentas_cargadas = True
        c.clasificaciones_consultadas = True
        self._resumen()
        self._render()

    def _cargar_cuentas(self):
        if self._task or not self.consulta.documentos:
            return
        try:
            self._aplicar_cuentas(self.api.consultar_clasificaciones(
                self.empresa_id, self.consulta.libro, self.consulta.periodo))
            if not any(c["activa"] and c["imputable"] for c in self._catalogo):
                self.message.setText("No hay cuentas activas e imputables. Abre Plan contable para registrar tus cuentas antes de asignarlas.")
            else:
                self.message.setText("Doble clic en Cuenta contable para asignar individualmente. Marca casillas y pulsa Asignar cuenta a seleccionados. "
                                     + ("Compras: cuenta de gasto o activo según corresponda." if self.consulta.libro == "rce"
                                        else "Ventas: cuenta de ingreso según corresponda."))
        except (SunatApiError, ValueError) as exc:
            self._cuentas_cargadas = False
            self.consulta.clasificaciones_consultadas = False
            for d in self.consulta.documentos:
                d["cuenta_contable"] = ""
            self._resumen()
            self._render()
            self.message.setText("No se pudieron consultar las cuentas guardadas: " + str(exc))

    def _plan(self):
        if self._task:
            return
        abrir_plan_contable(self, self.empresa_id, self.api)
        self._cargar_cuentas()

    def _filas_seleccionadas(self):
        if not self.selector.currentData() == -1:
            return []
        return sorted(self._seleccion)

    def _seleccion_importacion(self):
        """Los índices de previsualización del servidor empiezan en uno."""
        return {i + 1 for i in self._filas_seleccionadas()}

    def _marcar_todos(self, checked):
        if self.selector.currentData() != -1 or self._task:
            return
        self._seleccion = set(range(len(self.consulta.documentos))) if checked else set()
        self._render()

    def _marcar_fila(self, item):
        if self.selector.currentData() != -1 or item.column() != 0 or self._task:
            return
        indice = item.data(Qt.ItemDataRole.UserRole)
        if type(indice) is not int or not 0 <= indice < len(self.consulta.documentos):
            return
        if item.checkState() == Qt.CheckState.Checked:
            self._seleccion.add(indice)
        else:
            self._seleccion.discard(indice)
        self._habilitar_asignacion()

    def _estado_seleccion(self):
        normalizado = self.selector.currentData() == -1
        total = len(self.consulta.documentos or [])
        n = len(self._seleccion)
        self.seleccionar_todos.setVisible(normalizado)
        self.seleccion_info.setVisible(normalizado)
        self.xml_button.setVisible(normalizado)
        self.xml_info.setVisible(normalizado)
        self.xml_button.setEnabled(normalizado and total > 0 and not self._task)
        con_concepto = sum(bool(d.get("concepto")) for d in self.consulta.documentos or [])
        self.xml_info.setText(f"Conceptos XML: {con_concepto} de {total} · {total-con_concepto} por completar"
                              + (" · " + self.consulta.aviso_xml if self.consulta.aviso_xml else ""))
        self.seleccionar_todos.setEnabled(normalizado and total > 0 and not self._task)
        self.seleccionar_todos.blockSignals(True)
        self.seleccionar_todos.setCheckState(Qt.CheckState.Unchecked if not n else
            (Qt.CheckState.Checked if n == total else Qt.CheckState.PartiallyChecked))
        self.seleccionar_todos.blockSignals(False)
        no_asignables = sum(self._identidades[i] is None for i in self._seleccion)
        self.seleccion_info.setText(f"{n} de {total} seleccionados"
                                    + (f" · {no_asignables} no asignables" if no_asignables else "")
                                    + (" · Máximo 500 por asignación" if n > 500 else ""))

    def _habilitar_asignacion(self):
        if not hasattr(self, "asignar_button"):
            return
        normalizado = self.selector.currentData() == -1
        self._estado_seleccion()
        self.asignar_todos.setVisible(bool(self.api is not None and self.empresa_id is not None
                                           and self.consulta.documentos and normalizado))
        elegibles = [i for i, k in enumerate(self._identidades) if k is not None]
        self.asignar_todos.setEnabled(bool(self._cuentas_cargadas and not self._task and elegibles
                                          and (any(c["activa"] and c["imputable"] for c in self._catalogo)
                                               or any(self.consulta.documentos[i]["cuenta_contable"] for i in elegibles))))
        self.contabilizar_button.setEnabled(bool(self._puede_contabilizar and self._cuentas_cargadas
                                                  and not self._task and normalizado
                                                  and any(d.get("cuenta_contable") for d in self.consulta.documentos)))
        self.asignar_button.setVisible(bool(self.api is not None and self.empresa_id is not None
                                             and self.consulta.documentos and normalizado))
        rows = self._filas_seleccionadas()
        self.asignar_button.setEnabled(bool(self._cuentas_cargadas and not self._task and rows
                                            and len(rows) <= 500
                                            and all(self._identidades[i] is not None for i in rows)
                                            and (any(c["activa"] and c["imputable"] for c in self._catalogo)
                                                 or any(self.consulta.documentos[i]["cuenta_contable"] for i in rows))))

    def _cargar_xml(self):
        if self._task or self.selector.currentData() != -1 or not self.consulta.documentos:
            return
        rutas, _ = QFileDialog.getOpenFileNames(
            self, "Selecciona los XML o ZIP de los comprobantes", "", "Comprobantes electrónicos (*.xml *.zip)")
        if not rutas:
            return
        self._task = _XmlTask(rutas, self.consulta)
        self._task.signals.terminado.connect(self._xml_terminado)
        self.message.setText("Leyendo XML y buscando coincidencias de emisor, receptor, tipo, serie, número y fecha…")
        self._bloquear(True)
        QThreadPool.globalInstance().start(self._task)

    @Slot(object, str)
    def _xml_terminado(self, resultado, error):
        self._task = None
        if error:
            self.message.setText("No se cargaron los XML: " + error + " Se mantienen los conceptos previos.")
        else:
            aplicar_conceptos(self.consulta, resultado)
            self.consulta.aviso_xml = resultado.resumen()
            self.message.setText(resultado.resumen() + ". No se verificaron firmas digitales; no se modificó SUNAT ni MySQL.")
        self._bloquear(False)
        self._render()

    def _asignar_seleccion(self):
        self._asignar(self._filas_seleccionadas())

    def _asignar_periodo(self):
        indices = [i for i, key in enumerate(self._identidades) if key is not None]
        if len(indices) > 500:
            sin_cuenta = [i for i in indices if not self.consulta.documentos[i].get("cuenta_contable")]
            if not sin_cuenta:
                QMessageBox.information(self, "Asignación masiva",
                                        "Todos los comprobantes asignables ya tienen cuenta. Selecciona las filas que quieras modificar.")
                return
            if QMessageBox.question(self, "Asignación masiva",
                    f"Hay {len(indices)} comprobantes asignables. Se asignarán hasta 500 sin cuenta "
                    f"({len(sin_cuenta)} pendientes). Repite la operación para continuar. ¿Continuar?"
                    ) != QMessageBox.StandardButton.Yes:
                return
            self._asignar(sin_cuenta[:500])
            return
        if len(indices) != len(self._identidades):
            if QMessageBox.question(self, "Identidades no asignables",
                    f"{len(self._identidades) - len(indices)} filas ambiguas o incompletas quedarán sin cambios. ¿Continuar?"
                    ) != QMessageBox.StandardButton.Yes:
                return
        self._asignar(indices)

    def _asignar(self, indices, parent=None):
        if not self._cuentas_cargadas or self._task or not indices or len(indices) > 500 or any(self._identidades[i] is None for i in indices):
            return False
        dialog = _ElegirCuenta(parent or self, self._catalogo, len(indices),
                               self.consulta.documentos[indices[0]]["cuenta_contable"] if len(indices) == 1 else None)
        if dialog.exec() != QDialog.DialogCode.Accepted or dialog.combo.currentIndex() < 0:
            return False
        cuenta = dialog.combo.currentData() or None
        if QMessageBox.question(parent or self, "Confirmar clasificación local",
                f"{'Asignar la cuenta ' + cuenta if cuenta else 'Quitar la cuenta'} en {len(indices)} comprobante(s). "
                "Se reemplazará la clasificación anterior. ¿Continuar?") != QMessageBox.StandardButton.Yes:
            return False
        try:
            result = self.api.asignar_cuenta(self.empresa_id, self.consulta.libro, self.consulta.periodo,
                [documento_desde_identidad(self._identidades[i]) for i in indices], cuenta)
            self._aplicar_cuentas(result)
        except (SunatApiError, ValueError) as exc:
            self._cargar_cuentas()
            QMessageBox.warning(parent or self, "Clasificación contable", str(exc))
            return False
        self.message.setText(f"Clasificación guardada en MySQL para {len(indices)} comprobante(s). Sin cambios en SUNAT.")
        return True

    def _resumen(self):
        c = self.consulta
        texto = [c.aviso] if c.aviso else []
        if c.documentos is not None:
            observados = sum(bool(d["observaciones"]) for d in c.documentos)
            texto.append(f"{len(c.documentos)} comprobantes · {observados} con observaciones de revisión."
                         + (" Filas resaltadas en ámbar." if observados else ""))
            for moneda, g in resumen_totales(c):
                def importe(i):
                    return f"{g[i]:,.2f}" if g[i+3] < g[0] else "no informado"
                texto.append(f"{moneda}: {g[0]} · Base {importe(1)} · IGV {importe(2)} · Total {importe(3)}"
                             + (f" · Sin base/IGV/total: {g[4]}/{g[5]}/{g[6]}" if any(g[4:]) else ""))
            if self.api is not None:
                if self._cuentas_cargadas:
                    clasificados = sum(bool(d["cuenta_contable"]) for d in c.documentos)
                    ambiguos = sum(k is None for k in self._identidades)
                    texto.append(f"Cuenta principal: {clasificados} clasificados · {len(c.documentos)-clasificados} sin cuenta"
                                 + (f" · {ambiguos} identidades no asignables" if ambiguos else "")
                                 + ". Clasificación local; no es un asiento.")
                else:
                    texto.append("Clasificación en MySQL todavía no consultada.")
            else:
                texto.append("Cuenta contable: completar en Excel; no se guarda en MySQL.")
            texto.append("Importes de origen, sin conversión.")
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
        self.table.blockSignals(True)
        self.table.setUpdatesEnabled(False)
        self.table.clearSelection()
        self.table.clear()
        self.table.setColumnCount(len(headers) + int(normalizado))
        self.table.setHorizontalHeaderLabels(["Sel.", *headers] if normalizado else list(headers))
        self.table.setRowCount(len(pagina))
        for j, fila in enumerate(pagina):
            if normalizado:
                check = QTableWidgetItem()
                check.setData(Qt.ItemDataRole.UserRole, inicio + j)
                check.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
                check.setCheckState(Qt.CheckState.Checked if inicio + j in self._seleccion else Qt.CheckState.Unchecked)
                if fila.get("observaciones"):
                    check.setBackground(QColor(REVIEW_BG))
                    check.setToolTip("<qt>" + escape(" | ".join(fila["observaciones"])) + "</qt>")
                self.table.setItem(j, 0, check)
            valores = ((" | ".join(fila[k]) if k == "observaciones" else fila.get(k)) for k in CAMPOS) if normalizado else fila
            for i, valor in enumerate(valores, int(normalizado)):
                item = QTableWidgetItem("" if valor is None else str(valor))
                if normalizado and i == COL_CONCEPTO and not valor:
                    item.setText({
                        "SIN_DESCRIPCION": "XML sin descripción",
                        "CONFLICTO": "XML en conflicto",
                    }.get(estado_concepto(fila), "XML pendiente"))
                    item.setForeground(QColor("#aebdcb"))
                if normalizado and fila.get("observaciones"):
                    item.setBackground(QColor(REVIEW_BG))
                    item.setForeground(QColor(REVIEW_TEXT))
                    item.setToolTip("<qt>" + escape(" | ".join(fila["observaciones"])) + "</qt>")
                if normalizado and i == COL_CONCEPTO:
                    item.setToolTip("<qt>" + escape(str(valor or {
                        "SIN_DESCRIPCION": "Se encontró un XML del comprobante, pero sus ítems no tienen descripción.",
                        "CONFLICTO": "Se encontraron XML con descripciones distintas para el mismo comprobante. Verifica el original.",
                    }.get(estado_concepto(fila), "No se ha vinculado el XML original. Cárgalo para obtener la descripción de los ítems."))) +
                                    ("<br>" + escape(" | ".join(fila["observaciones"])) if fila.get("observaciones") else "") + "</qt>")
                self.table.setItem(j, i, item)
        if normalizado:
            for j, width in enumerate((52, 205, 120, 70, 80, 100, 100, 80, 145, 260, 90, 125, 110, 145, 145, 360, 230)):
                self.table.setColumnWidth(j, width)
        else:
            for j in range(len(headers)):
                self.table.setColumnWidth(j, 135)
        self.page_label.setText(f"{inicio+1}–{inicio+len(pagina)} de {len(filas)}" if filas else "0 filas")
        self.previous.setVisible(len(filas) > POR_PAGINA)
        self.next.setVisible(len(filas) > POR_PAGINA)
        self.previous.setEnabled(self._page > 0)
        self.next.setEnabled(inicio + POR_PAGINA < len(filas))
        if normalizado:
            # La cuenta se ve junto a la identidad sin desplazamiento horizontal.
            header = self.table.horizontalHeader()
            for logical in range(self.table.columnCount()):
                header.moveSection(header.visualIndex(logical), logical)
            header.moveSection(header.visualIndex(COL_CUENTA), 6)
            header.moveSection(header.visualIndex(COL_CONCEPTO), 7)
            self.table.horizontalHeaderItem(COL_CONCEPTO).setToolTip(
                "Descripción de los ítems del XML UBL asociado. Doble clic para ver el detalle; se incluye en Excel.")
        else:
            header = self.table.horizontalHeader()
            for logical in range(len(headers)):
                header.moveSection(header.visualIndex(logical), logical)
        self.table.setUpdatesEnabled(True)
        self.table.blockSignals(False)
        self._habilitar_asignacion()

    def _detalle(self, item):
        headers, filas, normalizado = self._vista()
        index = self._page * POR_PAGINA + item.row()
        fila = filas[index]
        if normalizado and item.column() == 0:
            return
        if normalizado and item.column() == COL_CUENTA and self._cuentas_cargadas:
            self._asignar([index])
            return
        valores = [(" | ".join(fila[k]) if k == "observaciones" else fila.get(k)) for k in CAMPOS] if normalizado else fila
        dialog = QDialog(self)
        dialog.setWindowTitle("Detalle de comprobante" if normalizado else "Detalle de fila TXT")
        dialog.resize(740, 580)
        layout = QVBoxLayout(dialog)
        detalle = QPlainTextEdit()
        detalle.setReadOnly(True)
        detalle.setPlainText("\n".join(f"{k}: {v if v is not None and v != '' else '—'}" for k, v in zip(headers, valores)))
        layout.addWidget(detalle)
        if normalizado and self.api is not None and self._cuentas_cargadas and self._identidades[index] is not None:
            if any(c["activa"] and c["imputable"] for c in self._catalogo) or fila["cuenta_contable"]:
                asignar = QPushButton("Asignar / cambiar cuenta")
                def cambiar():
                    if self._asignar([index], dialog):
                        dialog.accept()
                asignar.clicked.connect(cambiar)
                layout.addWidget(asignar)
        cerrar = QPushButton("Cerrar")
        cerrar.clicked.connect(dialog.accept)
        layout.addWidget(cerrar)
        dialog.exec()

    def _nombre(self):
        c = self.consulta
        return f"{c.libro.upper()}_{c.periodo}_" + ("local" if c.origen == "COMPROBANTES LOCALES" else "presentado" if c.origen == "REGISTRO PRESENTADO" else "propuesta")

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
        self._bloquear(True)
        QThreadPool.globalInstance().start(self._task)

    def _bloquear(self, ocupado):
        for widget in (self.seleccionar_todos, self.xml_button, self.table, self.selector,
                       self.previous, self.next, self.txt_button, self.zip_button,
                       self.excel_button, self.close_button, self.plan_button,
                       self.recargar_cuentas, self.asignar_button, self.asignar_todos,
                       self.import_button, self.contabilizar_button):
            widget.setEnabled(not ocupado)
        if not ocupado:
            self._habilitar_asignacion()

    @Slot(str)
    def _excel_terminado(self, error):
        self._task = None
        self.message.setText(f"No se pudo exportar: {error}" if error else "Excel guardado. No se modificaron MySQL ni SUNAT.")
        self._bloquear(False)
        self._render()

    def showEvent(self, event):
        super().showEvent(event)
        if self._centrar_al_mostrar:
            self._centrar_al_mostrar = False
            pantalla = self.screen()
            if pantalla:
                area = pantalla.availableGeometry()
                self.resize(min(self.width(), max(self.minimumWidth(), area.width()-40)),
                            min(self.height(), max(self.minimumHeight(), area.height()-60)))
                self.move(area.center() - self.rect().center())

    def reject(self):
        if not self._task:
            super().reject()

    def closeEvent(self, event):
        if self._task:
            event.ignore()
        else:
            super().closeEvent(event)
