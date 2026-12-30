from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from desktop.app.services.sunat_api_client import SunatApiClient
from desktop.app.views.cpe_view import CpeView
from desktop.app.views.buzon_view import BuzonView
from desktop.app.views.update_view import UpdateView
from desktop.app.views.comprobante_import_view import ComprobanteImportView
from desktop.app.views.sire_periodos_view import SirePeriodosView
from desktop.app.version import VERSION


APP_BG = "#0f1216"
SIDEBAR_BG = "#12171d"
CARD_BG = "#171e26"
CARD_SOFT = "#1c2530"
BORDER = "#2b3744"
TEXT = "#edf2f7"
MUTED = "#94a3b3"
BLUE = "#4da6ff"
GREEN = "#38c995"


class SunatWorkspaceView(QWidget):
    """Espacio de trabajo SUNAT posterior a una autenticación SIRE exitosa."""

    def __init__(
        self,
        empresa_id: int,
        empresa_label: str,
        parent=None,
        api_client: SunatApiClient | None = None,
        on_logout=None,
    ):
        super().__init__(parent)
        self.api = api_client or SunatApiClient()
        self.empresa_id = empresa_id
        self.empresa_label = empresa_label
        self.on_logout = on_logout
        self._apply_theme()
        self._build_ui()
        self._show_page(0)

    def _apply_theme(self):
        self.setStyleSheet(f"""
            QWidget {{
                background: {APP_BG};
                color: {TEXT};
                font-family: "Segoe UI";
                font-size: 10pt;
            }}
            QFrame#sidebar {{ background: {SIDEBAR_BG}; border-right: 1px solid {BORDER}; }}
            QFrame#topbar {{ background: {CARD_BG}; border-bottom: 1px solid {BORDER}; }}
            QFrame#panel {{ background: {CARD_BG}; border: 1px solid {BORDER}; border-radius: 12px; }}
            QLabel#brand {{ font-size: 18px; font-weight: 800; color: {TEXT}; }}
            QLabel#pageTitle {{ font-size: 22px; font-weight: 750; color: {TEXT}; }}
            QLabel#subtitle, QLabel#muted {{ color: {MUTED}; }}
            QLabel#connected {{ color: {GREEN}; font-weight: 700; }}
            QPushButton {{
                background: {CARD_SOFT}; color: {TEXT}; border: 1px solid {BORDER};
                border-radius: 8px; padding: 10px 12px; text-align: left;
            }}
            QPushButton:hover {{ background: #263544; border-color: #40566b; }}
            QPushButton#navActive {{ background: #20364a; border: 1px solid {BLUE}; color: white; }}
            QPushButton#primary {{ background: {BLUE}; border: none; color: white; font-weight: 750; }}
            QPushButton#primary:hover {{ background: #69b4ff; }}
            QLineEdit, QComboBox {{
                background: {CARD_SOFT}; border: 1px solid {BORDER}; border-radius: 8px;
                padding: 9px 10px; min-height: 20px;
            }}
            QLineEdit:focus, QComboBox:focus {{ border: 1px solid {BLUE}; }}
            QTableWidget {{
                background: {CARD_SOFT}; alternate-background-color: #202a35;
                gridline-color: {BORDER}; border: 1px solid {BORDER}; border-radius: 8px;
            }}
            QHeaderView::section {{
                background: {CARD_BG}; color: {MUTED}; padding: 8px;
                border: none; border-bottom: 1px solid {BORDER}; font-weight: 700;
            }}
        """)

    def _build_ui(self):
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(218)
        side = QVBoxLayout(sidebar)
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
            ("✉   Buzón SUNAT", 3),
            ("⇢   Guías de remisión", 4),
            ("▤   Comprobantes", 5),
            ("↻   Actualizar sistema", 6),
        ]
        for label, index in entries:
            button = QPushButton(label)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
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
        top.setContentsMargins(22, 12, 22, 12)
        company = QLabel(self.empresa_label)
        company.setStyleSheet("font-weight: 700;")
        top.addWidget(company)
        top.addStretch()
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
        self.buzon_view = BuzonView(self.empresa_id, self.empresa_label)
        self.pages.addWidget(self.buzon_view)
        self.pages.addWidget(self._build_gre_page())
        self.comprobantes_view = ComprobanteImportView(
            self.empresa_id, self.empresa_label, api_client=self.api
        )
        self.comprobantes_view.busy_changed.connect(self._operation_busy_changed)
        self.pages.addWidget(self.comprobantes_view)
        self.update_view = UpdateView()
        self.pages.addWidget(self.update_view)
        main.addWidget(self.pages, 1)

        root.addWidget(sidebar)
        root.addLayout(main, 1)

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
            ("Buzón SUNAT", "Consulta dentro del portal SOL integrado."),
            ("GRE", "Guías de remisión electrónica."),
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

    def _build_gre_page(self):
        page, layout = self._page_shell(
            "Guías de remisión electrónica",
            "Gestión de guías de remisión remitente y transportista.",
        )
        panel, panel_layout = self._panel(
            "Módulo en desarrollo",
            "La autenticación GRE está contemplada en la arquitectura, pero todavía "
            "no se ha completado ni validado el flujo de emisión y consulta. "
            "Este acceso se habilitará cuando terminemos su integración con SUNAT.",
        )
        panel_layout.addWidget(QLabel("Estado: pendiente de implementación"))
        layout.addWidget(panel)
        layout.addStretch()
        return page

    def _show_page(self, index: int):
        self.pages.setCurrentIndex(index)
        for position, button in enumerate(self.nav_buttons):
            button.setObjectName("navActive" if position == index else "")
            button.style().unpolish(button)
            button.style().polish(button)

    def _operation_busy_changed(self, busy: bool):
        # No cambiar de sesión ni iniciar otra petición con el mismo cliente
        # mientras se consulta SIRE/CPE o se importa un lote.
        for button in self.nav_buttons:
            button.setEnabled(not busy)
        self.logout_button.setEnabled(not busy)

    def _logout(self):
        if self.comprobantes_view.is_busy or self.sire_view.is_busy or self.cpe_view.is_busy:
            return
        worker = self.update_view._worker
        if worker is not None and worker.isRunning():
            QMessageBox.information(
                self, "Actualizar sistema", "Espera a que termine la actualización antes de salir."
            )
            return
        self.buzon_view.close_session()
        if callable(self.on_logout):
            self.on_logout()
