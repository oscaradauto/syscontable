from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from desktop.app.services.sunat_api_client import SunatApiClient, SunatApiError
from desktop.app.views.update_view import UpdateView
from desktop.app.views.comprobante_import_view import ComprobanteImportView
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
            ("⇢   Guías de remisión", 3),
            ("▤   Comprobantes", 4),
            ("↻   Actualizar sistema", 5),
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
        self.pages.addWidget(self._build_sire_page())
        self.pages.addWidget(self._build_cpe_page())
        self.pages.addWidget(self._build_gre_page())
        self.comprobantes_view = ComprobanteImportView(
            self.empresa_id, self.empresa_label, api_client=self.api
        )
        self.comprobantes_view.busy_changed.connect(self._import_busy_changed)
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

    def _build_sire_page(self):
        page, layout = self._page_shell(
            "SIRE · Sistema Integrado de Registros Electrónicos",
            "Consulta los períodos habilitados para el Registro de Ventas (RVIE) "
            "y el Registro de Compras (RCE).",
        )
        panel, panel_layout = self._panel(
            "Consulta de períodos",
            "Selecciona el libro electrónico que deseas consultar en SUNAT.",
        )
        controls = QHBoxLayout()
        self.book_combo = QComboBox()
        self.book_combo.addItem("RVIE · Registro de Ventas", "rvie")
        self.book_combo.addItem("RCE · Registro de Compras", "rce")
        self.sire_button = QPushButton("Consultar períodos")
        self.sire_button.setObjectName("primary")
        self.sire_button.clicked.connect(self._consultar_periodos_sire)
        controls.addWidget(self.book_combo, 1)
        controls.addWidget(self.sire_button)
        panel_layout.addLayout(controls)
        self.sire_message = QLabel("Selecciona RVIE o RCE para iniciar la consulta.")
        self.sire_message.setObjectName("muted")
        self.sire_message.setWordWrap(True)
        panel_layout.addWidget(self.sire_message)
        self.sire_table = QTableWidget(0, 0)
        self.sire_table.setVisible(False)
        self.sire_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.sire_table.setAlternatingRowColors(True)
        self.sire_table.horizontalHeader().setStretchLastSection(True)
        panel_layout.addWidget(self.sire_table)
        layout.addWidget(panel)
        layout.addStretch()
        return page

    def _build_cpe_page(self):
        page, layout = self._page_shell(
            "Consulta de comprobantes electrónicos",
            "Verifica la validez de una factura, boleta o nota emitida electrónicamente.",
        )
        panel, form_area = self._panel(
            "Datos del comprobante",
            "La consulta utiliza la autorización independiente de Consulta CPE configurada para esta empresa.",
        )
        form = QFormLayout()
        form.setVerticalSpacing(12)
        self.cpe_ruc = QLineEdit()
        self.cpe_ruc.setPlaceholderText("RUC del emisor · 11 dígitos")
        self.cpe_type = QComboBox()
        self.cpe_type.addItem("Factura", "01")
        self.cpe_type.addItem("Boleta", "03")
        self.cpe_type.addItem("Nota de crédito", "07")
        self.cpe_type.addItem("Nota de débito", "08")
        self.cpe_serie = QLineEdit()
        self.cpe_serie.setPlaceholderText("Ej. F001")
        self.cpe_number = QLineEdit()
        self.cpe_number.setPlaceholderText("Número correlativo")
        self.cpe_date = QLineEdit()
        self.cpe_date.setPlaceholderText("dd/mm/aaaa")
        self.cpe_amount = QLineEdit()
        self.cpe_amount.setPlaceholderText("Importe total (opcional)")
        form.addRow("RUC emisor:", self.cpe_ruc)
        form.addRow("Tipo comprobante:", self.cpe_type)
        form.addRow("Serie:", self.cpe_serie)
        form.addRow("Número:", self.cpe_number)
        form.addRow("Fecha emisión:", self.cpe_date)
        form.addRow("Importe:", self.cpe_amount)
        form_area.addLayout(form)
        self.cpe_button = QPushButton("Consultar validez")
        self.cpe_button.setObjectName("primary")
        self.cpe_button.clicked.connect(self._consultar_cpe)
        form_area.addWidget(self.cpe_button)
        self.cpe_result = QLabel("Completa los datos para consultar el comprobante.")
        self.cpe_result.setObjectName("muted")
        self.cpe_result.setWordWrap(True)
        form_area.addWidget(self.cpe_result)
        layout.addWidget(panel)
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

    def _consultar_periodos_sire(self):
        libro = self.book_combo.currentData()
        nombre = self.book_combo.currentText()
        self.sire_button.setEnabled(False)
        self.sire_message.setText(f"Consultando {nombre} en SUNAT...")
        self.sire_table.setVisible(False)
        try:
            result = self.api.consultar_periodos_sire(self.empresa_id, libro)
        except SunatApiError as error:
            self.sire_message.setText(f"No se pudo consultar SIRE: {error}")
            QMessageBox.warning(self, "Consulta SIRE", str(error))
            return
        finally:
            self.sire_button.setEnabled(True)

        if isinstance(result, list):
            periods = result
        elif isinstance(result, dict):
            periods = result.get("lisPeriodos")
            if periods is None:
                periods = result.get("periodos", [])
            if not isinstance(periods, list):
                periods = []
        else:
            periods = []

        if not periods:
            self.sire_table.setRowCount(0)
            self.sire_table.setColumnCount(0)
            self.sire_message.setText(
                f"SUNAT respondió correctamente para {nombre}, pero no reportó "
                "períodos disponibles para esta empresa."
            )
            return

        normalized = [
            item if isinstance(item, dict) else {"Detalle": str(item)}
            for item in periods
        ]
        preferred = [
            ("Ejercicio", ("numEjercicio", "ejercicio")),
            ("Período", ("perTributario", "periodo", "periodoTributario")),
            ("Código de estado", ("codEstado", "codigoEstado")),
            ("Estado", ("desEstado", "estado", "descripcionEstado")),
        ]
        columns = []
        for label, aliases in preferred:
            key = next(
                (alias for alias in aliases if any(alias in row for row in normalized)),
                None,
            )
            if key:
                columns.append((label, key))
        known = {key for _, key in columns}
        for row in normalized:
            for key in row:
                if key not in known:
                    columns.append((str(key), key))
                    known.add(key)

        self.sire_table.clear()
        self.sire_table.setColumnCount(len(columns))
        self.sire_table.setHorizontalHeaderLabels([label for label, _ in columns])
        self.sire_table.setRowCount(len(normalized))
        for row_index, row in enumerate(normalized):
            for column_index, (_, key) in enumerate(columns):
                value = row.get(key, "")
                self.sire_table.setItem(
                    row_index, column_index,
                    QTableWidgetItem("" if value is None else str(value)),
                )
        self.sire_table.resizeColumnsToContents()
        self.sire_table.setVisible(True)
        self.sire_message.setText(
            f"SUNAT devolvió {len(normalized)} período(s) para {nombre}."
        )

    def _consultar_cpe(self):
        ruc = self.cpe_ruc.text().strip()
        serie = self.cpe_serie.text().strip().upper()
        number = self.cpe_number.text().strip()
        date = self.cpe_date.text().strip()
        amount = self.cpe_amount.text().strip()
        if len(ruc) != 11 or not ruc.isdigit():
            QMessageBox.warning(self, "Dato inválido", "El RUC debe contener 11 dígitos.")
            return
        if len(serie) != 4 or not number.isdigit() or int(number) <= 0:
            QMessageBox.warning(
                self, "Dato inválido",
                "La serie debe tener 4 caracteres y el número debe ser mayor que cero.",
            )
            return
        datos = {
            "numRuc": ruc,
            "codComp": self.cpe_type.currentData(),
            "numeroSerie": serie,
            "numero": int(number),
            "fechaEmision": date,
        }
        if amount:
            try:
                datos["monto"] = float(amount.replace(",", "."))
            except ValueError:
                QMessageBox.warning(self, "Dato inválido", "El importe no tiene un formato válido.")
                return

        self.cpe_button.setEnabled(False)
        self.cpe_result.setText("Consultando la validez del comprobante en SUNAT...")
        try:
            result = self.api.consultar_validez_cpe(self.empresa_id, datos)
        except SunatApiError as error:
            self.cpe_result.setText(f"No se pudo completar la consulta: {error}")
            QMessageBox.warning(self, "Consulta CPE", str(error))
            return
        finally:
            self.cpe_button.setEnabled(True)
        self.cpe_result.setText(
            "Respuesta recibida de SUNAT:\n"
            + "\n".join(f"{key}: {value}" for key, value in result.items())
        )

    def _import_busy_changed(self, busy: bool):
        # No cambiar de sesión ni iniciar otra petición con el mismo cliente
        # mientras se valida o confirma un lote.
        for button in self.nav_buttons:
            button.setEnabled(not busy)
        self.logout_button.setEnabled(not busy)

    def _logout(self):
        if self.comprobantes_view.is_busy:
            return
        worker = self.update_view._worker
        if worker is not None and worker.isRunning():
            QMessageBox.information(
                self, "Actualizar sistema", "Espera a que termine la actualización antes de salir."
            )
            return
        if callable(self.on_logout):
            self.on_logout()
