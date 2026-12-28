from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from desktop.app.services.sunat_api_client import (
    SunatApiClient,
    SunatApiError,
)


# Identidad visual inspirada en translate/ui.py.
APP_BG = "#0f1216"
CARD_BG = "#151a20"
CARD_BG_SOFT = "#181e25"
BORDER = "#2a323c"
TEXT = "#f0f2f5"
MUTED = "#8f9baa"
MUTED_DARK = "#687584"
BLUE = "#4da6ff"


class SunatConfigView(QWidget):
    """Pantalla de configuración y prueba de conexión SUNAT."""

    def __init__(self, parent=None, api_client: SunatApiClient | None = None):
        super().__init__(parent)
        self.api = api_client or SunatApiClient()
        self._has_sunat_config = False
        self.setWindowTitle("Syscontable - Configuración SUNAT")
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is not None:
            available = screen.availableGeometry()
            initial_width = max(420, min(820, available.width() - 24))
            initial_height = max(360, min(760, available.height() - 48))
            self.resize(initial_width, initial_height)
            self.setMinimumSize(
                min(560, initial_width),
                min(420, initial_height),
            )
        else:
            self.resize(820, 700)
            self.setMinimumSize(560, 420)
        self._apply_theme()
        self._build_ui()

        self._load_companies()

    def _apply_theme(self):
        self.setStyleSheet(
            f"""
            QWidget {{
                background-color: {APP_BG};
                color: {TEXT};
                font-family: "Segoe UI";
                font-size: 10pt;
            }}
            QFrame#card, QGroupBox {{
                background-color: {CARD_BG};
                border: 1px solid {BORDER};
                border-radius: 12px;
            }}
            QGroupBox {{
                margin-top: 12px;
                padding: 16px 12px 12px 12px;
                font-weight: 700;
            }}
            QGroupBox::title {{
                subcontrol-origin: margin;
                left: 14px;
                padding: 0 6px;
                color: {TEXT};
            }}
            QLabel#pageTitle {{
                font-size: 20px;
                font-weight: 750;
                color: {TEXT};
                background: transparent;
            }}
            QLabel#subtitle, QLabel#muted {{
                color: {MUTED};
                background: transparent;
            }}
            QLabel#statusTitle {{
                font-size: 13px;
                font-weight: 700;
                background: transparent;
            }}
            QLineEdit, QComboBox {{
                background-color: {CARD_BG_SOFT};
                border: 1px solid {BORDER};
                border-radius: 8px;
                padding: 9px 10px;
                min-height: 20px;
                selection-background-color: {BLUE};
            }}
            QLineEdit:focus, QComboBox:focus {{
                border: 1px solid {BLUE};
            }}
            QComboBox::drop-down {{
                border: none;
                width: 26px;
            }}
            QComboBox QAbstractItemView {{
                background-color: {CARD_BG};
                color: {TEXT};
                selection-background-color: #263d54;
                border: 1px solid {BORDER};
            }}
            QPushButton {{
                background-color: rgba(255,255,255,15);
                color: {TEXT};
                border-radius: 16px;
                padding: 9px 16px;
                border: 1px solid rgba(255,255,255,25);
                font-weight: 650;
            }}
            QPushButton:hover {{
                background-color: rgba(255,255,255,25);
            }}
            QPushButton:disabled {{
                color: {MUTED_DARK};
                background-color: #1b2026;
                border-color: {BORDER};
            }}
            QPushButton#primaryButton {{
                background-color: {BLUE};
                color: white;
                border: none;
                font-weight: 750;
            }}
            QPushButton#primaryButton:hover {{
                background-color: #69b4ff;
            }}
            QPushButton#primaryButton:disabled {{
                background-color: #26313c;
                color: #6f7b88;
            }}
            QScrollBar:vertical {{
                background: transparent;
                width: 7px;
                margin: 4px 0;
            }}
            QScrollBar::handle:vertical {{
                background: rgba(255,255,255,45);
                border-radius: 3px;
                min-height: 25px;
            }}
            """
        )

    def _build_ui(self):
        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        scroll_area.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        scroll_area.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )

        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)
        scroll_area.setWidget(content)
        outer_layout.addWidget(scroll_area)

        header = QHBoxLayout()
        heading = QVBoxLayout()
        title = QLabel("Configuración de conexión SUNAT")
        title.setObjectName("pageTitle")
        heading.addWidget(title)
        header.addLayout(heading)
        header.addStretch()
        self.header_badge = QLabel("●  SERVICIOS SUNAT")
        self.header_badge.setStyleSheet(
            f"color: {BLUE}; font-size: 9pt; font-weight: 750;"
        )
        header.addWidget(self.header_badge, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(header)

        company_group = QGroupBox("Empresa")
        company_form = QFormLayout(company_group)
        company_form.setHorizontalSpacing(16)
        company_form.setVerticalSpacing(12)
        self.company_combo = QComboBox()
        self.company_combo.currentIndexChanged.connect(
            self._on_company_changed
        )
        company_form.addRow("Empresa activa:", self.company_combo)
        root.addWidget(company_group)

        credentials_group = QGroupBox("Credenciales de API SUNAT")
        credentials_form = QFormLayout(credentials_group)
        credentials_form.setHorizontalSpacing(16)
        credentials_form.setVerticalSpacing(12)

        self.client_id_input = QLineEdit()
        self.client_id_input.setPlaceholderText("Client ID de la aplicación SUNAT")
        credentials_form.addRow("Client ID:", self.client_id_input)

        self.usuario_sol_input = QLineEdit()
        self.usuario_sol_input.setPlaceholderText("Usuario SOL (se conserva si lo dejas vacío)")
        credentials_form.addRow("Usuario SOL:", self.usuario_sol_input)

        self.clave_sol_input = QLineEdit()
        self.clave_sol_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.clave_sol_input.setPlaceholderText("Clave SOL (se conserva si la dejas vacía)")
        credentials_form.addRow("Clave SOL:", self.clave_sol_input)

        self.client_secret_input = QLineEdit()
        self.client_secret_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.client_secret_input.setPlaceholderText("Client Secret (se conserva si lo dejas vacío)")
        credentials_form.addRow("Client Secret:", self.client_secret_input)

        self.environment_combo = QComboBox()
        self.environment_combo.addItem("Producción (API oficial SUNAT)", "produccion")
        credentials_form.addRow("Ambiente:", self.environment_combo)
        root.addWidget(credentials_group)

        connection_group = QGroupBox("Servicio SUNAT")
        connection_form = QFormLayout(connection_group)
        connection_form.setHorizontalSpacing(16)
        connection_form.setVerticalSpacing(10)

        self.service_combo = QComboBox()
        self.service_combo.addItem("SIRE - RVIE / RCE", "sire")
        self.service_combo.addItem("GRE - Guías de remisión", "gre")
        self.service_combo.addItem(
            "Consulta integrada de validez CPE",
            "consulta_cpe",
        )
        connection_form.addRow("Servicio:", self.service_combo)
        root.addWidget(connection_group)

        sire_group = QGroupBox("Consulta de períodos SIRE")
        sire_layout = QVBoxLayout(sire_group)
        sire_controls = QHBoxLayout()
        self.sire_book_combo = QComboBox()
        self.sire_book_combo.addItem("RVIE - Registro de Ventas", "rvie")
        self.sire_book_combo.addItem("RCE - Registro de Compras", "rce")
        self.sire_query_button = QPushButton("Consultar períodos")
        self.sire_query_button.clicked.connect(self._consultar_periodos_sire)
        sire_controls.addWidget(QLabel("Libro:"))
        sire_controls.addWidget(self.sire_book_combo, 1)
        sire_controls.addWidget(self.sire_query_button)
        sire_layout.addLayout(sire_controls)
        self.sire_result_label = QLabel(
            "Selecciona una empresa configurada y consulta los períodos disponibles."
        )
        self.sire_result_label.setObjectName("muted")
        self.sire_result_label.setWordWrap(True)
        sire_layout.addWidget(self.sire_result_label)
        self.sire_table = QTableWidget(0, 0)
        self.sire_table.setVisible(False)
        self.sire_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.sire_table.setAlternatingRowColors(True)
        self.sire_table.horizontalHeader().setStretchLastSection(True)
        self.sire_table.setMinimumHeight(150)
        sire_layout.addWidget(self.sire_table)
        root.addWidget(sire_group)

        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        self.save_button = QPushButton("Guardar configuración")
        self.save_button.clicked.connect(self._save_configuration)
        self.test_button = QPushButton("Probar conexión")
        self.test_button.setObjectName("primaryButton")
        self.test_button.clicked.connect(self._test_connection)
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.test_button)
        root.addLayout(buttons)

        self.status_label = QLabel("Conecta con el backend para comenzar.")
        self.status_label.setObjectName("muted")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)
        root.addStretch()

    def _selected_empresa_id(self) -> int | None:
        value = self.company_combo.currentData()
        return int(value) if value is not None else None

    def refresh_companies(self):
        """Actualiza el selector al volver a la pestaña SUNAT."""
        self._load_companies()

    def _load_companies(self):
        self.status_label.setText("Consultando empresas...")
        try:
            companies = self.api.listar_empresas()
        except SunatApiError as error:
            self.status_label.setText(str(error))
            return

        self.company_combo.blockSignals(True)
        self.company_combo.clear()
        for company in companies:
            label = f"{company['ruc']}  ·  {company['razon_social']}"
            self.company_combo.addItem(label, company["id"])
        self.company_combo.blockSignals(False)

        self.status_label.setText(
            f"Se cargaron {len(companies)} empresa(s) activa(s)."
            if companies
            else "No hay empresas activas registradas."
        )
        if companies:
            self._on_company_changed(self.company_combo.currentIndex())
        else:
            self._on_company_changed(-1)

    def _on_company_changed(self, _index: int):
        self.client_id_input.clear()
        self.usuario_sol_input.clear()
        self.clave_sol_input.clear()
        self.client_secret_input.clear()
        self.environment_combo.setCurrentIndex(0)
        self._has_sunat_config = False

        empresa_id = self._selected_empresa_id()
        if empresa_id is None:
            self.status_label.setText("Selecciona una empresa activa para continuar.")
            self.save_button.setText("Guardar configuración")
            self.save_button.setEnabled(False)
            self.test_button.setEnabled(False)
            return

        self.save_button.setEnabled(True)
        self.test_button.setEnabled(False)
        self.status_label.clear()
        try:
            config = self.api.obtener_configuracion(empresa_id)
        except SunatApiError as error:
            self.status_label.setText(f"No se pudo consultar la configuración: {error}")
            self.save_button.setEnabled(False)
            self.test_button.setEnabled(False)
            return

        if config is None:
            self._has_sunat_config = False
            self.save_button.setText("Guardar configuración")
            self.status_label.setText(
                "Empresa sin configuración SUNAT. Completa los datos y guarda."
            )
        else:
            self._has_sunat_config = True
            self.save_button.setText("Guardar configuración")
            self.test_button.setEnabled(True)
            self.environment_combo.setCurrentIndex(
                max(0, self.environment_combo.findData(config.get("ambiente")))
            )
            self.client_id_input.setText(config.get("client_id") or "")

    def _save_configuration(self):
        empresa_id = self._selected_empresa_id()
        if empresa_id is None:
            QMessageBox.warning(
                self, "Empresa requerida",
                "Selecciona una empresa activa.",
            )
            return

        values = {
            "client_id": self.client_id_input.text().strip(),
            "usuario_sol": self.usuario_sol_input.text().strip() or None,
            "clave_sol": self.clave_sol_input.text() or None,
            "client_secret": self.client_secret_input.text() or None,
        }
        if not values["client_id"] or (
            not self._has_sunat_config
            and not all(values[key] for key in ("usuario_sol", "clave_sol", "client_secret"))
        ):
            QMessageBox.warning(
                self, "Datos incompletos",
                "Para una configuración nueva completa Client ID, Usuario SOL, "
                "Clave SOL y Client Secret. Si ya existe, basta con Client ID "
                "y puedes dejar vacíos los secretos que quieras conservar.",
            )
            return

        was_existing = self._has_sunat_config
        if was_existing:
            answer = QMessageBox.question(
                self,
                "Configuración existente",
                "La empresa ya tiene una configuración SUNAT guardada. "
                "¿Deseas actualizarla con los datos ingresados?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return

        values["ambiente"] = self.environment_combo.currentData()
        self.save_button.setEnabled(False)
        self.status_label.setText("Guardando configuración SUNAT...")
        try:
            self.api.guardar_configuracion(empresa_id, values)
        except SunatApiError as error:
            self.status_label.setText(f"No se pudo guardar: {error}")
            QMessageBox.critical(self, "Error al guardar", str(error))
            return
        finally:
            self.save_button.setEnabled(True)

        self._has_sunat_config = True
        self.test_button.setEnabled(True)
        self.clave_sol_input.clear()
        self.client_secret_input.clear()
        self.save_button.setText("Guardar configuración")
        self.status_label.setText(
            "Configuración guardada. Ya puedes probar la conexión."
        )
        message = (
            "La configuración SUNAT se actualizó correctamente."
            if was_existing
            else "La configuración SUNAT se registró correctamente."
        )
        QMessageBox.information(self, "Configuración SUNAT", message)
        self.status_label.setText(message)

    def _consultar_periodos_sire(self):
        empresa_id = self._selected_empresa_id()
        if empresa_id is None or not self._has_sunat_config:
            QMessageBox.warning(
                self,
                "Configuración requerida",
                "Selecciona una empresa con configuración SUNAT guardada.",
            )
            return

        libro = self.sire_book_combo.currentData()
        nombre_libro = self.sire_book_combo.currentText()
        self.sire_query_button.setEnabled(False)
        self.sire_table.setVisible(False)
        self.sire_result_label.setText(
            f"Consultando períodos {nombre_libro} en SUNAT..."
        )
        try:
            result = self.api.consultar_periodos_sire(empresa_id, libro)
        except SunatApiError as error:
            self.sire_result_label.setText(f"No se pudo consultar SIRE: {error}")
            QMessageBox.warning(self, "Consulta SIRE", str(error))
            return
        finally:
            self.sire_query_button.setEnabled(True)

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
            self.sire_result_label.setText(
                f"SUNAT respondió correctamente para {nombre_libro}, "
                "pero no reportó períodos disponibles para esta empresa."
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
            if any(alias in row for row in normalized for alias in aliases):
                columns.append((label, aliases[0] if any(
                    aliases[0] in row for row in normalized
                ) else next(alias for alias in aliases if any(alias in row for row in normalized))))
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
                    row_index,
                    column_index,
                    QTableWidgetItem("" if value is None else str(value)),
                )
        self.sire_table.resizeColumnsToContents()
        self.sire_table.setVisible(True)
        self.sire_result_label.setText(
            f"SUNAT devolvió {len(normalized)} período(s) para {nombre_libro}."
        )

    def _test_connection(self):
        empresa_id = self._selected_empresa_id()
        if empresa_id is None:
            QMessageBox.warning(
                self, "Empresa requerida",
                "Selecciona una empresa activa.",
            )
            return

        if not self._has_sunat_config:
            QMessageBox.warning(
                self,
                "Configuración requerida",
                "Primero guarda la configuración SUNAT de esta empresa.",
            )
            return

        self.test_button.setEnabled(False)
        self.status_label.setText("Solicitando autenticación a SUNAT...")
        try:
            result = self.api.probar_conexion(
                empresa_id,
                self.service_combo.currentData(),
            )
        except SunatApiError as error:
            self.status_label.setText(f"Conexión no validada: {error}")
            QMessageBox.warning(
                self, "No se pudo conectar con SUNAT", str(error)
            )
            return
        finally:
            self.test_button.setEnabled(True)

        self.status_label.setText(
            f"SUNAT autenticó correctamente el servicio {result['servicio']} "
            f"en ambiente {result['ambiente']}."
        )
        QMessageBox.information(
            self,
            "Conexión SUNAT correcta",
            "SUNAT aceptó la autenticación y emitió un token. "
            "El token permanece protegido en la memoria del backend; "
            "su valor no se muestra ni se almacena en el escritorio.",
        )
