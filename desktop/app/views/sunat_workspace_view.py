from html import escape
from math import ceil
from time import monotonic

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QProgressDialog,
    QStackedWidget,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from desktop.app.services.sunat_api_client import SunatApiClient
from desktop.app.services.buzon_preparacion import PreparacionBuzon, CredencialesBuzon
from desktop.app.services.buzon_worker import BuzonWorker
from desktop.app.views.cpe_view import CpeView
from desktop.app.views.update_view import UpdateView
from desktop.app.views.comprobante_import_view import ComprobanteImportView
from desktop.app.views.sire_periodos_view import SirePeriodosView
from desktop.app.views.plan_contable_view import PlanContableView
from desktop.app.views.libro_diario_view import LibroDiarioView
from desktop.app.views.informes_contables_view import InformesContablesView
from desktop.app.views.cartera_view import CarteraView
from desktop.app.version import VERSION
from desktop.app.ui.theme import sidebar_menu_icon


class SunatWorkspaceView(QWidget):
    """Espacio de trabajo SUNAT posterior a una autenticación SIRE exitosa."""

    def __init__(
        self,
        empresa_id: int,
        empresa_label: str,
        parent=None,
        api_client: SunatApiClient | None = None,
        on_logout=None,
        preparacion_buzon: PreparacionBuzon | None = None,
        buzon_habilitado: bool = False,
        buzon_ruc: str = "",
        buzon_navegador: str = "msedge",
        buzon_visible: bool = False,
    ):
        super().__init__(parent)
        self.api = api_client or SunatApiClient()
        self.empresa_id = empresa_id
        self.empresa_label = empresa_label
        self.on_logout = on_logout
        self._preparacion_buzon = preparacion_buzon
        self._buzon_habilitado = buzon_habilitado
        self._buzon_ruc = buzon_ruc
        self._buzon_navegador = buzon_navegador
        self._buzon_visible = buzon_visible
        self._buzon_intentado = False
        self._buzon_cancelado = False
        self._reintento_buzon = None
        self._reintento_vence = 0.0
        self._buzon_estado = None
        self._buzon_reintentar = None
        self._buzon_worker = None
        self._buzon_dialogo = None
        self.resultado_buzon = None
        self._vencimiento_buzon = QTimer(self)
        self._vencimiento_buzon.setSingleShot(True)
        self._vencimiento_buzon.setTimerType(Qt.TimerType.PreciseTimer)
        self._vencimiento_buzon.timeout.connect(self.invalidar_preparacion_buzon)
        if preparacion_buzon is not None:
            restante = preparacion_buzon.restante_ms()
            if restante:
                self._vencimiento_buzon.start(restante)
            else:
                self.invalidar_preparacion_buzon()
        self._build_ui()
        self._show_page(0)

    def invalidar_preparacion_buzon(self):
        self._vencimiento_buzon.stop()
        if self._preparacion_buzon is not None:
            self._preparacion_buzon.invalidar()
            self._preparacion_buzon = None
        if self._reintento_buzon is not None:
            self._reintento_buzon.invalidar()
            self._reintento_buzon = None
        self._reintento_vence = 0.0
        if self._buzon_reintentar is not None:
            self._buzon_reintentar.hide()
        if (self._buzon_estado is not None and not self.buzon_en_curso
                and self.resultado_buzon is None):
            self._buzon_estado.setText("La preparación temporal ya no está disponible. Vuelve a conectar SUNAT desde Salir.")

    def retirar_credenciales_buzon(self, ruc: str) -> CredencialesBuzon:
        """Punto de entrega de uso único para la fase de conexión SOL."""
        preparacion = self._preparacion_buzon
        try:
            if preparacion is None:
                raise ValueError("La preparación del Buzón no está disponible. Conecta SUNAT nuevamente.")
            return preparacion.retirar(self.empresa_id, ruc)
        finally:
            self.invalidar_preparacion_buzon()

    @property
    def buzon_en_curso(self) -> bool:
        # Mantener la sesión activa hasta que se procese finished, incluso
        # si el hilo acaba de terminar y tiene señales pendientes.
        return self._buzon_worker is not None

    def _abrir_buzon(self):
        """La única entrada automática al motor es el clic del menú."""
        if not self._buzon_habilitado or self.buzon_en_curso:
            return
        self._show_page(10)
        if not self._buzon_intentado:
            self._buzon_intentado = True
            self.iniciar_prueba_buzon(self._buzon_ruc, navegador=self._buzon_navegador,
                                     visible=self._buzon_visible)

    def iniciar_prueba_buzon(self, ruc: str, *, navegador="msedge", visible=False):
        """Solo a solicitud del módulo: una entrega dentro de su vigencia."""
        if self.buzon_en_curso or not self._buzon_habilitado:
            return
        if self.pages.currentIndex() != 10:
            return
        self.resultado_buzon = None
        restante = self._preparacion_buzon.restante_ms() if self._preparacion_buzon else 0
        vence = monotonic() + restante / 1000
        try:
            credenciales = self.retirar_credenciales_buzon(ruc)
        except ValueError:
            mensaje = "La preparación temporal no está disponible. Vuelve a conectar SUNAT desde Salir."
            self._buzon_estado.setText(mensaje)
            QMessageBox.warning(self, "Buzón SUNAT", mensaje)
            return
        self._lanzar_buzon(credenciales, ruc, navegador, visible, vence)

    def _probar_buzon_visible(self):
        """Un segundo intento, decidido por el usuario, solo antes del primer envío."""
        if self.buzon_en_curso or self.pages.currentIndex() != 10:
            return
        datos, vence = self._reintento_buzon, self._reintento_vence
        self._reintento_buzon = None
        self.invalidar_preparacion_buzon()
        if (datos is None or monotonic() >= vence or datos.empresa_id != self.empresa_id
                or datos.ruc != self._buzon_ruc):
            if datos is not None:
                datos.invalidar()
            self._buzon_estado.setText("La preparación venció. Vuelve a conectar SUNAT desde Salir.")
            return
        self._lanzar_buzon(datos, self._buzon_ruc, self._buzon_navegador, True, vence)

    def _lanzar_buzon(self, credenciales, ruc, navegador, visible, vence):
        self._buzon_cancelado = False
        self._buzon_estado.setText("Conectando con Buzón SUNAT…")
        self._buzon_worker = BuzonWorker(
            credenciales, empresa_id=self.empresa_id, ruc=ruc,
            navegador=navegador, visible=visible, vence=vence, parent=self,
        )
        dialogo = QProgressDialog("Conectando con Buzón SUNAT…", "Cancelar", 0, 5, self)
        dialogo.setWindowTitle("Buzón SUNAT · prueba de conexión")
        dialogo.setWindowModality(Qt.WindowModality.WindowModal)
        dialogo.setAutoClose(False)
        dialogo.setAutoReset(False)
        dialogo.setMinimumDuration(0)
        dialogo.setMinimumWidth(400)
        dialogo.setValue(0)
        self._buzon_dialogo = dialogo
        dialogo.canceled.connect(self.cancelar_prueba_buzon)
        self._buzon_worker.progreso.connect(self._actualizar_prueba_buzon)
        self._buzon_worker.finished.connect(self._finalizar_prueba_buzon)
        self._operation_busy_changed(True)
        dialogo.show()
        self._buzon_worker.start()

    def cancelar_prueba_buzon(self):
        if self._buzon_worker is not None:
            self._buzon_cancelado = True
            self._buzon_worker.requestInterruption()
            if self._buzon_dialogo is not None:
                self._buzon_dialogo.setLabelText("Cancelando; esperando cierre seguro del navegador…")

    def esperar_fin_buzon(self):
        """Cierre del proceso fuera del flujo normal de ventanas."""
        if self._buzon_worker is not None:
            self._buzon_worker.requestInterruption()
            self._buzon_worker.wait()
            self._buzon_worker.descartar_recuperacion()
        self.resultado_buzon = None
        self.invalidar_preparacion_buzon()

    def _actualizar_prueba_buzon(self, evento):
        if not self.buzon_en_curso:
            return
        print(f"Buzón SUNAT: {evento.porcentaje}% · {evento.mensaje}", flush=True)
        if self._buzon_dialogo is not None and not self._buzon_dialogo.wasCanceled():
            self._buzon_dialogo.setLabelText(evento.mensaje)
            self._buzon_dialogo.setMaximum(evento.total)
            self._buzon_dialogo.setValue(evento.completadas)

    def _finalizar_prueba_buzon(self):
        worker = self._buzon_worker
        if worker is None:
            return
        dialogo = self._buzon_dialogo
        self._buzon_worker = self._buzon_dialogo = None
        if dialogo is not None:
            dialogo.hide()
            dialogo.deleteLater()
        # Los resultados quedan únicamente en la sesión de la misma empresa.
        self.resultado_buzon = worker.resultado
        error = worker.error
        cancelado = worker.cancelado or self._buzon_cancelado
        avance = worker.completadas * 20
        recuperacion, vence = worker.retirar_recuperacion()
        worker.deleteLater()
        self._operation_busy_changed(False)
        if cancelado:
            self.resultado_buzon = None
            if recuperacion is not None:
                recuperacion.invalidar()
                recuperacion = None
        if recuperacion is not None:
            restante = ceil((vence - monotonic()) * 1000)
            if restante > 0:
                self._reintento_buzon = recuperacion
                self._reintento_vence = vence
                self._vencimiento_buzon.start(restante)
                self._buzon_reintentar.show()
            else:
                recuperacion.invalidar()
        if self.resultado_buzon is not None:
            n = len(self.resultado_buzon.notificaciones.registros)
            m = len(self.resultado_buzon.mensajes.registros)
            self._buzon_estado.setText(f"Consulta completada. Notificaciones: {n} · Mensajes: {m}.")
            print(f"Buzón SUNAT: prueba completada. Notificaciones: {n}; mensajes: {m}.", flush=True)
            QMessageBox.information(self, "Buzón SUNAT",
                                    f"Consulta completada.\nNotificaciones: {n}\nMensajes: {m}\n"
                                    "No se abrieron mensajes ni adjuntos. La sesión temporal se cerró.")
        elif cancelado:
            self._buzon_estado.setText("Consulta cancelada. SIRE continúa activo. Vuelve a conectar SUNAT para otra consulta.")
            print("Buzón SUNAT: consulta cancelada.", flush=True)
        else:
            siguiente = ("Puedes probar con el navegador visible mediante el botón de esta pantalla. "
                         "No se abrirá por sí solo." if self._reintento_buzon is not None else
                         "Para realizar otra prueba, vuelve a conectar SUNAT desde Salir.")
            mensaje = (f"Consulta no completada ({avance}%).\n{error or 'Sin resultado.'}\n"
                       f"La sesión SIRE sigue activa. {siguiente}")
            self._buzon_estado.setText(mensaje)
            print(f"Buzón SUNAT: prueba detenida ({avance}%). {error or 'Sin resultado.'}", flush=True)
            QMessageBox.warning(self, "Buzón SUNAT", mensaje)

    def closeEvent(self, event):
        if self.buzon_en_curso:
            event.ignore()
            self.cancelar_prueba_buzon()
            return
        self.resultado_buzon = None
        self.invalidar_preparacion_buzon()
        super().closeEvent(event)

    def _build_ui(self):
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.sidebar = QFrame()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setFixedWidth(218)
        side = QVBoxLayout(self.sidebar)
        side.setContentsMargins(14, 22, 14, 16)
        side.setSpacing(9)

        brand = QLabel(f"SYSCONTABLE  v{VERSION}")
        brand.setObjectName("brand")
        side.addWidget(brand)
        side.addSpacing(22)

        self.nav_buttons = []
        entries = [
            ("⌂   Resumen", 0),
            ("▦   SIRE · RVIE / RCE", 1),
            ("▤   Consulta de CPE", 2),
            ("▤   Comprobantes", 3),
            ("▤   Plan contable", 4),
            ("▤   Libro Diario", 5),
            ("▤   Informes contables", 6),
            ("▤   Cuentas por cobrar", 7),
            ("▤   Cuentas por pagar", 8),
            ("↻   Actualizar sistema", 9),
        ]
        if self._buzon_habilitado:
            entries.insert(2, ("▤   Buzón SUNAT", 10))
        for label, index in entries:
            button = QPushButton(label)
            button.setProperty("pageIndex", index)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            if index == 10:
                button.clicked.connect(self._abrir_buzon)
            else:
                button.clicked.connect(lambda checked=False, page=index: self._show_page(page))
            self.nav_buttons.append(button)
            side.addWidget(button)

        side.addStretch()
        self.logout_button = QPushButton("←   Salir")
        self.logout_button.clicked.connect(self._logout)
        side.addWidget(self.logout_button)

        main = QVBoxLayout()
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)

        topbar = QFrame()
        topbar.setObjectName("topbar")
        top = QHBoxLayout(topbar)
        top.setContentsMargins(10, 7, 22, 7)
        top.setSpacing(12)
        # El botón vive fuera del panel lateral: nunca desaparece al ocultarlo.
        self.sidebar_toggle = QPushButton()
        self.sidebar_toggle.setObjectName("sidebarToggle")
        self.sidebar_toggle.setIcon(sidebar_menu_icon())
        self.sidebar_toggle.setIconSize(QSize(20, 20))
        self.sidebar_toggle.setFixedSize(34, 32)
        self.sidebar_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sidebar_toggle.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.sidebar_toggle.setCheckable(True)
        self.sidebar_toggle.setChecked(True)
        self.sidebar_toggle.setAccessibleDescription("Muestra u oculta el menú sin cambiar la pantalla actual.")
        self.sidebar_toggle.toggled.connect(self._set_sidebar_visible)
        top.addWidget(self.sidebar_toggle)
        self.sidebar_toggle.setToolTip("Ocultar menú lateral")
        self.sidebar_toggle.setAccessibleName("Ocultar menú lateral")

        company = QLabel(self.empresa_label)
        company.setObjectName("companyName")
        company.setTextFormat(Qt.TextFormat.PlainText)
        company.setToolTip(f"<p>{escape(self.empresa_label)}</p>")
        company.setMinimumWidth(0)
        company.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        top.addWidget(company, 1)
        connected = QLabel(f"●  SIRE AUTENTICADO  ·  v{VERSION}")
        connected.setObjectName("connected")
        top.addWidget(connected)
        main.addWidget(topbar)

        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_home_page())
        self.sire_view = SirePeriodosView(self.empresa_id, self.api)
        self.sire_view.busy_changed.connect(self._operation_busy_changed)
        self.pages.addWidget(self.sire_view)
        self.cpe_view = CpeView(self.empresa_id, self.api)
        self.cpe_view.busy_changed.connect(self._operation_busy_changed)
        self.pages.addWidget(self.cpe_view)
        self.comprobantes_view = ComprobanteImportView(
            self.empresa_id, self.empresa_label, api_client=self.api
        )
        self.comprobantes_view.busy_changed.connect(self._operation_busy_changed)
        self.pages.addWidget(self.comprobantes_view)
        self.plan_contable_view = PlanContableView(self.empresa_id, self.api)
        self.pages.addWidget(self.plan_contable_view)
        self.libro_diario_view = LibroDiarioView(self.empresa_id, self.api)
        self.libro_diario_view.busy_changed.connect(self._operation_busy_changed)
        self.pages.addWidget(self.libro_diario_view)
        self.informes_view = InformesContablesView(self.empresa_id, self.api)
        self.informes_view.busy_changed.connect(self._operation_busy_changed)
        self.pages.addWidget(self.informes_view)
        self.cobrar_view = CarteraView(self.empresa_id,self.api,"VENTA")
        self.pagar_view = CarteraView(self.empresa_id,self.api,"COMPRA")
        for vista in (self.cobrar_view,self.pagar_view):
            vista.busy_changed.connect(self._operation_busy_changed)
            self.pages.addWidget(vista)
        self.update_view = UpdateView()
        self.update_view.busy_changed.connect(self._operation_busy_changed)
        self.pages.addWidget(self.update_view)
        if self._buzon_habilitado:
            self.pages.addWidget(self._build_buzon_page())
        main.addWidget(self.pages, 1)

        root.addWidget(self.sidebar)
        root.addLayout(main, 1)

    def _set_sidebar_visible(self, visible: bool):
        """Cambiar solo la geometría, sin recargar o cambiar el módulo en uso."""
        self.sidebar.setVisible(visible)
        action = "Ocultar menú lateral" if visible else "Mostrar menú lateral"
        self.sidebar_toggle.setToolTip(action)
        self.sidebar_toggle.setAccessibleName(action)

    def _page_shell(self, title: str, subtitle: str):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(28, 26, 28, 24)
        layout.setSpacing(16)
        heading = QLabel(title)
        heading.setObjectName("pageTitle")
        layout.addWidget(heading)
        description = QLabel(subtitle)
        description.setObjectName("subtitle")
        description.setWordWrap(True)
        layout.addWidget(description)
        return page, layout

    def _panel(self, title: str, description: str = ""):
        panel = QFrame()
        panel.setObjectName("panel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        heading = QLabel(title)
        heading.setStyleSheet("font-weight: 750; font-size: 12pt;")
        layout.addWidget(heading)
        if description:
            text = QLabel(description)
            text.setObjectName("muted")
            text.setWordWrap(True)
            layout.addWidget(text)
        return panel, layout

    def _build_home_page(self):
        page, layout = self._page_shell(
            "Centro de operaciones SUNAT",
            "Administra las consultas y servicios tributarios de la empresa seleccionada.",
        )
        status_panel, status_layout = self._panel(
            "Conexión establecida",
            "SUNAT aceptó las credenciales del servicio SIRE. El token se conserva "
            "en el backend y no se expone en esta aplicación.",
        )
        status = QLabel("●  SIRE disponible")
        status.setObjectName("connected")
        status_layout.addWidget(status)
        layout.addWidget(status_panel)

        modules = QHBoxLayout()
        for title, detail in [
            ("SIRE", "Consulta de períodos RVIE y RCE."),
            ("Consulta CPE", "Verificación de validez de comprobantes."),
            ("Comprobantes", "Importación y revisión de compras y ventas."),
        ]:
            panel, panel_layout = self._panel(title, detail)
            modules.addWidget(panel)
        layout.addLayout(modules)
        note = QLabel(
            "La disponibilidad de cada operación depende de los permisos y credenciales "
            "que SUNAT tenga habilitados para la empresa."
        )
        note.setObjectName("muted")
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch()
        return page

    def _build_buzon_page(self):
        page, layout = self._page_shell("Buzón SUNAT", "Consulta de notificaciones y mensajes de la empresa activa.")
        panel, contenido = self._panel("Estado de la consulta")
        self._buzon_estado = QLabel("Consulta pendiente.")
        self._buzon_estado.setWordWrap(True)
        self._buzon_estado.setTextFormat(Qt.TextFormat.PlainText)
        contenido.addWidget(self._buzon_estado)
        self._buzon_reintentar = QPushButton("Probar con navegador visible")
        self._buzon_reintentar.setObjectName("primaryButton")
        self._buzon_reintentar.clicked.connect(self._probar_buzon_visible)
        self._buzon_reintentar.hide()
        contenido.addWidget(self._buzon_reintentar)
        layout.addWidget(panel)
        layout.addStretch()
        return page

    def _show_page(self, index: int):
        if self.pages.widget(index) in (self.informes_view,self.cobrar_view,self.pagar_view) and self.pages.currentIndex() != index:
            self.pages.widget(index).invalidar()
        if self.pages.widget(index) is self.libro_diario_view and self.pages.currentIndex() != index:
            self.libro_diario_view._cambiar_periodo()
        self.pages.setCurrentIndex(index)
        for button in self.nav_buttons:
            button.setObjectName("navActive" if button.property("pageIndex") == index else "")
            button.style().unpolish(button)
            button.style().polish(button)

    def _operation_busy_changed(self, busy: bool):
        busy = busy or self.buzon_en_curso
        # No cambiar de sesión ni iniciar otra petición con el mismo cliente
        # mientras se consulta SIRE/CPE o se importa un lote.
        for button in self.nav_buttons:
            button.setEnabled(not busy)
        self.logout_button.setEnabled(not busy)

    def _logout(self):
        if self.buzon_en_curso:
            return
        if self.comprobantes_view.is_busy or self.sire_view.is_busy or self.cpe_view.is_busy or self.libro_diario_view.is_busy or self.informes_view.is_busy or self.cobrar_view.is_busy or self.pagar_view.is_busy:
            return
        if self.update_view.is_busy:
            QMessageBox.information(
                self, "Actualizar sistema", "Espera a que termine la actualización antes de salir."
            )
            return
        self.resultado_buzon = None
        self.invalidar_preparacion_buzon()
        if callable(self.on_logout):
            self.on_logout()
