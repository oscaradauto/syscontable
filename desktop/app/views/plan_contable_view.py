"""Administración del plan contable de la empresa activa (solo MySQL)."""
import csv
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)
from desktop.app.services.plan_contable import COLUMNAS, leer_plan_csv
from desktop.app.services.sunat_api_client import SunatApiError


class CuentaForm(QDialog):
    def __init__(self, parent, cuenta=None):
        super().__init__(parent)
        self.setWindowTitle("Editar cuenta" if cuenta else "Nueva cuenta")
        self.resize(530, 240)
        layout = QFormLayout(self)
        self.codigo = QLineEdit((cuenta or {}).get("codigo", ""))
        self.codigo.setMaxLength(12)
        self.codigo.setReadOnly(cuenta is not None)
        self.nombre = QLineEdit((cuenta or {}).get("nombre", ""))
        self.nombre.setMaxLength(200)
        self.imputable = QCheckBox("Permitir asignación a comprobantes")
        self.imputable.setChecked((cuenta or {}).get("imputable", True))
        self.activa = QCheckBox("Cuenta activa")
        self.activa.setChecked((cuenta or {}).get("activa", True))
        layout.addRow("Código:", self.codigo)
        layout.addRow("Nombre:", self.nombre)
        layout.addRow(self.imputable)
        layout.addRow(self.activa)
        nota = QLabel("Para crear una subcuenta, registra primero su cuenta superior como agrupación (sin permitir asignación).")
        nota.setWordWrap(True)
        layout.addRow(nota)
        actions = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        actions.button(QDialogButtonBox.StandardButton.Save).setText("Guardar cuenta")
        actions.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        actions.accepted.connect(self.accept)
        actions.rejected.connect(self.reject)
        layout.addRow(actions)

    def datos(self):
        return {"codigo": self.codigo.text().strip(), "nombre": self.nombre.text().strip(),
                "imputable": self.imputable.isChecked(), "activa": self.activa.isChecked()}


class ComprobantesAsignadosDialog(QDialog):
    """Consulta paginada, de solo lectura, de las referencias de cada cuenta."""
    FUENTES = {"CLASIFICACION": "Clasificación", "DIARIO": "Libro Diario", "CARTERA": "Cobros y pagos"}

    def __init__(self, parent, empresa_id, api, cuentas, codigo=None):
        super().__init__(parent)
        self.empresa_id, self.api = empresa_id, api
        self.setWindowTitle("Comprobantes con cuentas asignadas")
        self.resize(1150, 650)
        layout = QVBoxLayout(self)
        title = QLabel("Comprobantes con cuentas asignadas")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        ayuda = QLabel("Consulta todas las referencias de la empresa. Una cuenta agrupadora incluye sus subcuentas. "
                       "Un comprobante puede aparecer en más de una cuenta u origen.")
        ayuda.setWordWrap(True)
        layout.addWidget(ayuda)
        filtros = QHBoxLayout()
        filtros.addWidget(QLabel("Cuenta:"))
        self.cuenta = QComboBox()
        self.cuenta.addItem("Todas las cuentas", None)
        self.cuenta.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cuenta.setMinimumContentsLength(22)
        for c in cuentas:
            self.cuenta.addItem(c["codigo"] + " · " + c["nombre"], c["codigo"])
        if codigo is not None:
            self.cuenta.setCurrentIndex(max(0, self.cuenta.findData(codigo)))
        filtros.addWidget(self.cuenta, 2)
        filtros.addWidget(QLabel("Origen:"))
        self.origen = QComboBox()
        self.origen.addItem("Todos los orígenes", None)
        for k, nombre in self.FUENTES.items():
            self.origen.addItem(nombre, k)
        filtros.addWidget(self.origen, 1)
        self.consultar = QPushButton("Consultar comprobantes")
        self.consultar.setObjectName("primary")
        self.consultar.clicked.connect(lambda: self.cargar(1))
        filtros.addWidget(self.consultar)
        layout.addLayout(filtros)
        self.info = QLabel("")
        self.info.setWordWrap(True)
        self.info.setTextFormat(Qt.TextFormat.PlainText)
        self.info.setObjectName("summary")
        layout.addWidget(self.info)
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Período", "Operación", "Comprobante", "RUC / documento",
                                              "Cliente / proveedor", "Cuenta contable", "Origen / referencia"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        for i, w in ((0, 90), (1, 92), (2, 155), (3, 125), (5, 116), (6, 200)):
            self.table.setColumnWidth(i, w)
        layout.addWidget(self.table, 1)
        acciones = QHBoxLayout()
        self.anterior = QPushButton("Anterior")
        self.siguiente = QPushButton("Siguiente")
        self.anterior.clicked.connect(lambda: self.cargar(self.pagina - 1))
        self.siguiente.clicked.connect(lambda: self.cargar(self.pagina + 1))
        self.paginacion = QLabel("")
        acciones.addWidget(self.anterior)
        acciones.addWidget(self.paginacion)
        acciones.addWidget(self.siguiente)
        acciones.addStretch()
        cerrar = QPushButton("Cerrar")
        cerrar.clicked.connect(self.accept)
        acciones.addWidget(cerrar)
        layout.addLayout(acciones)
        self.pagina = 1
        self.cuenta.currentIndexChanged.connect(self._invalidar)
        self.origen.currentIndexChanged.connect(self._invalidar)
        self.cargar(1)

    def _invalidar(self, *_):
        self.pagina = 1
        self.table.setRowCount(0)
        self.paginacion.setText("")
        self.anterior.setEnabled(False)
        self.siguiente.setEnabled(False)
        self.info.setText("Pulsa Consultar comprobantes para aplicar los filtros.")

    def cargar(self, pagina):
        if pagina < 1:
            return
        self._invalidar()
        try:
            r = self.api.comprobantes_asignados(self.empresa_id, self.cuenta.currentData(),
                                                self.origen.currentData(), pagina)
            if (not isinstance(r, dict) or r.get("empresa_id") != self.empresa_id
                    or r.get("pagina") != pagina or not isinstance(r.get("filas"), list)
                    or not isinstance(r.get("total"), int) or not isinstance(r.get("por_pagina"), int)
                    or r["por_pagina"] < 1):
                raise ValueError("Respuesta no válida de la consulta.")
            if pagina > 1 and not r["filas"]:
                self.cargar(1)
                return
            self.pagina = pagina
            self.table.setRowCount(len(r["filas"]))
            for i, fila in enumerate(r["filas"]):
                fuente = self.FUENTES.get(fila["origen"], fila["origen"])
                if fila["origen"] == "DIARIO":
                    fuente += " · Asiento " + str(fila["referencia"])
                elif fila["origen"] == "CARTERA":
                    fuente += " · CP-" + str(fila["referencia"])
                valores = (fila["periodo"], "Compra" if fila["operacion"] == "COMPRA" else "Venta",
                           f"{fila['tipo']} / {fila['serie']}-{fila['numero']}",
                           fila["contraparte"] or "No disponible", fila["razon_social"] or "No disponible",
                           fila["cuenta"], fuente)
                for j, valor in enumerate(valores):
                    item = QTableWidgetItem(str(valor))
                    item.setToolTip(str(valor))
                    self.table.setItem(i, j, item)
            total, tam = r["total"], r["por_pagina"]
            self.info.setText(f"{total} referencias encontradas." if total else "No hay comprobantes vinculados a los filtros seleccionados.")
            self.paginacion.setText(f"Página {pagina} de {max(1, (total + tam - 1)//tam)}")
            self.anterior.setEnabled(pagina > 1)
            self.siguiente.setEnabled(pagina*tam < total)
        except (SunatApiError, ValueError, KeyError, TypeError) as exc:
            self.table.setRowCount(0)
            self.info.setText("No se pudieron consultar los comprobantes: " + str(exc))


class PlanContableView(QWidget):
    def __init__(self, empresa_id, api, parent=None):
        super().__init__(parent)
        self.empresa_id, self.api = empresa_id, api
        self.cuentas = []
        self.cargado = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 18)
        title = QLabel("Plan contable")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        self.info = QLabel("Administra las cuentas de la empresa activa. Los códigos se conservan como texto.")
        self.info.setWordWrap(True)
        self.info.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.info)
        bar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar por código o nombre")
        self.search.textChanged.connect(self._render)
        bar.addWidget(self.search, 1)
        self.reload = QPushButton("Actualizar")
        self.reload.clicked.connect(self.cargar)
        bar.addWidget(self.reload)
        self.ver_asignados = QPushButton("Ver comprobantes asignados")
        self.ver_asignados.clicked.connect(lambda: self._ver_asignados())
        bar.addWidget(self.ver_asignados)
        layout.addLayout(bar)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Código", "Nombre de cuenta", "Tipo", "Estado"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 130)
        self.table.setColumnWidth(2, 160)
        self.table.setColumnWidth(3, 110)
        self.table.itemSelectionChanged.connect(self._sync)
        self.table.itemDoubleClicked.connect(lambda *_: self._editar())
        layout.addWidget(self.table, 1)
        self.vacio = QLabel("Todavía no hay cuentas contables. Usa Nueva cuenta o Importar plan CSV para registrar tu propio catálogo.")
        self.vacio.setWordWrap(True)
        self.vacio.setObjectName("summary")
        self.vacio.setVisible(False)
        layout.addWidget(self.vacio)
        actions = QHBoxLayout()
        self.nueva = QPushButton("Nueva cuenta")
        self.nueva.setObjectName("primary")
        self.nueva.clicked.connect(self._nueva)
        self.editar = QPushButton("Editar cuenta")
        self.editar.clicked.connect(self._editar)
        self.eliminar = QPushButton("Eliminar cuenta")
        self.eliminar.clicked.connect(self._eliminar)
        self.eliminar.setToolTip("Elimina la cuenta seleccionada si no tiene subcuentas ni movimientos.")
        self.importar = QPushButton("Importar plan CSV")
        self.importar.clicked.connect(self._importar)
        plantilla = QPushButton("Plantilla CSV")
        plantilla.clicked.connect(self._plantilla)
        for btn in (self.nueva, self.editar, self.eliminar, self.importar, plantilla):
            actions.addWidget(btn)
        actions.addStretch()
        self.vaciar = QPushButton("Eliminar cuentas sin uso")
        self.vaciar.setToolTip("Elimina únicamente las cuentas sin referencias, conservando las cuentas en uso y sus agrupadoras.")
        self.vaciar.clicked.connect(self._vaciar)
        actions.addWidget(self.vaciar)
        layout.addLayout(actions)
        self._sync()

    def showEvent(self, event):
        super().showEvent(event)
        self.cargar()

    def _sync(self):
        self.nueva.setEnabled(self.cargado)
        self.editar.setEnabled(self.cargado and self.table.currentRow() >= 0 and bool(self.table.selectedItems()))
        self.eliminar.setEnabled(self.editar.isEnabled())
        self.importar.setEnabled(self.cargado)
        self.vaciar.setEnabled(self.cargado and bool(self.cuentas))
        self.ver_asignados.setEnabled(self.cargado)
        self.vacio.setVisible(self.cargado and not self.cuentas)
        self.search.setEnabled(self.cargado and bool(self.cuentas))

    def _render(self, *_):
        consulta = self.search.text().strip().casefold()
        self.table.setRowCount(0)
        for cuenta in self.cuentas:
            if consulta not in (cuenta["codigo"] + " " + cuenta["nombre"]).casefold():
                continue
            i = self.table.rowCount()
            self.table.insertRow(i)
            for j, v in enumerate((cuenta["codigo"], cuenta["nombre"],
                                   "Imputable" if cuenta["imputable"] else "Agrupación",
                                   "Activa" if cuenta["activa"] else "Inactiva")):
                self.table.setItem(i, j, QTableWidgetItem(v))
        self._sync()

    def _aplicar(self, cuentas):
        if not isinstance(cuentas, list):
            raise ValueError("La API local no devolvió el plan contable.")
        self.cuentas = cuentas
        self.cargado = True
        self.info.setText(f"{len(cuentas)} cuentas · {sum(c['activa'] and c['imputable'] for c in cuentas)} disponibles para asignar.")
        self._render()

    def cargar(self):
        try:
            self._aplicar(self.api.listar_cuentas(self.empresa_id))
        except (SunatApiError, ValueError) as exc:
            self.cargado = False
            self.cuentas = []
            self.info.setText("No se pudo consultar el plan: " + str(exc))
            self._render()

    def _guardar(self, datos, editar=False):
        try:
            result = (self.api.editar_cuenta(self.empresa_id, datos[0]) if editar
                      else self.api.agregar_cuentas(self.empresa_id, datos))
            self._aplicar(result)
            return True
        except (SunatApiError, ValueError) as exc:
            QMessageBox.warning(self, "Plan contable", str(exc))
            return False

    def _nueva(self):
        if self.cargado:
            dialog = CuentaForm(self)
            while dialog.exec() == QDialog.DialogCode.Accepted:
                if self._guardar([dialog.datos()]):
                    break

    def _editar(self):
        row = self.table.currentRow()
        if not self.cargado or row < 0 or not self.table.selectedItems():
            return
        codigo = self.table.item(row, 0).text()
        cuenta = next(c for c in self.cuentas if c["codigo"] == codigo)
        dialog = CuentaForm(self, cuenta)
        while dialog.exec() == QDialog.DialogCode.Accepted:
            if self._guardar([dialog.datos()], editar=True):
                break

    def _eliminar(self):
        row = self.table.currentRow()
        if not self.cargado or row < 0 or not self.table.selectedItems():
            return
        codigo = self.table.item(row, 0).text()
        cuenta = next(c for c in self.cuentas if c["codigo"] == codigo)
        if QMessageBox.question(
                self, "Eliminar cuenta",
                f"¿Eliminar definitivamente la cuenta {codigo} · {cuenta['nombre']} de esta empresa? "
                "Solo se puede eliminar si no tiene subcuentas ni movimientos.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        try:
            self._aplicar(self.api.eliminar_cuenta(self.empresa_id, cuenta))
            QMessageBox.information(self, "Plan contable", f"Cuenta {codigo} eliminada correctamente.")
        except (SunatApiError, ValueError) as exc:
            QMessageBox.warning(self, "No se pudo eliminar la cuenta", str(exc))
            self.cargar()

    def _ver_asignados(self, todas=False):
        if not self.cargado:
            return
        codigo = None
        if not todas and self.table.selectedItems() and self.table.currentRow() >= 0:
            codigo = self.table.item(self.table.currentRow(), 0).text()
        ComprobantesAsignadosDialog(self, self.empresa_id, self.api, self.cuentas, codigo).exec()

    def _vaciar(self):
        if not self.cargado or not self.cuentas:
            return
        try:
            preview = self.api.previsualizar_depuracion_plan(self.empresa_id)
            if (not isinstance(preview, dict) or preview.get("empresa_id") != self.empresa_id
                    or not isinstance(preview.get("libres"), list)
                    or not isinstance(preview.get("protegidas"), list)):
                raise ValueError("No se pudo determinar qué cuentas están libres.")
            libres, protegidas = preview["libres"], preview["protegidas"]
            if not libres:
                QMessageBox.information(self, "Eliminar cuentas sin uso",
                    f"No hay cuentas libres para eliminar. Se conservan {len(protegidas)} cuentas en uso o agrupadoras.")
                self._ver_asignados(todas=True)
                return
            if QMessageBox.question(self, "Eliminar cuentas sin uso",
                f"Cuentas que se eliminarán: {len(libres)}.\nCuentas protegidas que se conservarán: {len(protegidas)}.\n\n"
                "Se eliminarán las cuentas libres, también las creadas manualmente. "
                "No se cambiarán comprobantes, asientos, cobros, pagos ni otras empresas. "
                "Se conservarán las agrupadoras necesarias. ¿Confirmas la eliminación?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            resultado = self.api.depurar_plan_contable(self.empresa_id, libres)
            if (not isinstance(resultado, dict) or resultado.get("empresa_id") != self.empresa_id
                    or not isinstance(resultado.get("eliminadas"), int)
                    or not isinstance(resultado.get("cuentas"), list)
                    or not isinstance(resultado.get("protegidas"), list)):
                raise ValueError("No se pudo verificar el resultado. Actualiza el plan contable.")
            self.search.clear()
            self._aplicar(resultado["cuentas"])
            QMessageBox.information(self, "Limpieza completada",
                f"Cuentas eliminadas: {resultado['eliminadas']}.\n"
                f"Cuentas conservadas por uso o jerarquía: {len(resultado['protegidas'])}.")
            if resultado["protegidas"]:
                self._ver_asignados(todas=True)
        except (SunatApiError, ValueError) as exc:
            QMessageBox.warning(self, "No se pudo completar la limpieza", str(exc))
            self.cargar()

    def _plantilla(self):
        path, _ = QFileDialog.getSaveFileName(self, "Guardar plantilla", "plan_contable.csv", "CSV (*.csv)")
        if path:
            try:
                with Path(path).open("w", encoding="utf-8-sig", newline="") as f:
                    writer = csv.DictWriter(f, fieldnames=COLUMNAS)
                    writer.writeheader()

            except OSError as exc:
                QMessageBox.warning(self, "Plantilla", str(exc))

    def _importar(self):
        if not self.cargado:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Abrir plan de cuentas", "", "CSV (*.csv)")
        if not path:
            return
        try:
            with Path(path).open("rb") as f:
                cuentas = leer_plan_csv(f.read(2 * 1024 * 1024 + 1))
        except (OSError, ValueError, UnicodeError, csv.Error) as exc:
            QMessageBox.warning(self, "Importar plan", str(exc))
            return
        if QMessageBox.question(
                self, "Importar plan", f"Agregar {len(cuentas)} cuentas al plan de la empresa. "
                "Se rechazará todo el lote si contiene códigos existentes o una jerarquía inválida. ¿Continuar?") == QMessageBox.StandardButton.Yes:
            self._guardar(cuentas)


def abrir_plan_contable(parent, empresa_id, api):
    dialog = QDialog(parent)
    dialog.setWindowTitle("Plan contable · Empresa activa")
    dialog.resize(970, 610)
    layout = QVBoxLayout(dialog)
    layout.addWidget(PlanContableView(empresa_id, api), 1)
    close = QPushButton("Cerrar")
    close.clicked.connect(dialog.accept)
    layout.addWidget(close)
    dialog.exec()
