from datetime import datetime
from time import monotonic

from PySide6.QtCore import Qt, QTimer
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
GREEN = "#5cb85c"
ORANGE = "#ffa64d"
RED = "#d9534f"


class SunatConfigView(QWidget):
    """Pantalla de configuración y prueba de conexión SUNAT."""

    def __init__(self, parent=None, api_client: SunatApiClient | None = None):
        super().__init__(parent)
        self.api = api_client or SunatApiClient()
        self._has_sunat_config = False
        self._token_expires_at: float | None = None
        self._last_authentication: datetime | None = None

        self.setWindowTitle("Syscontable - Configuración SUNAT")
        self.resize(820, 760)
        self.setMinimumSize(700, 650)
        self._apply_theme()
        self._build_ui()

        self.expiration_timer = QTimer(self)
        self.expiration_timer.setInterval(1000)
        self.expiration_timer.timeout.connect(self._refresh_token_status)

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
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        header = QHBoxLayout()
        heading = QVBoxLayout()
        title = QLabel("Configuración de conexión SUNAT")
        title.setObjectName("pageTitle")
        subtitle = QLabel(
            "Administra las credenciales y valida la autenticación "
            "de cada empresa."
        )
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)
        heading.addWidget(title)
        heading.addWidget(subtitle)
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
        self.environment_combo.addItem("Producción", "produccion")
        self.environment_combo.addItem("Beta", "beta")
        credentials_form.addRow("Ambiente:", self.environment_combo)
        root.addWidget(credentials_group)

        help_text = QLabel(
            "Los secretos se envían al backend y se almacenan cifrados. "
            "Por seguridad, no se recuperan ni se muestran en el escritorio. "
            "Si ya existe una configuración, deja vacíos los secretos que no "
            "necesites cambiar; se conservarán cifrados en el backend."
        )
        help_text.setObjectName("muted")
        help_text.setWordWrap(True)
        root.addWidget(help_text)

        self.config_status_card = QFrame()
        self.config_status_card.setObjectName("card")
        config_layout = QVBoxLayout(self.config_status_card)
        config_layout.setContentsMargins(16, 12, 16, 12)
        config_layout.setSpacing(5)
        self.config_status_title = QLabel("Configuración SUNAT")
        self.config_status_title.setObjectName("statusTitle")
        self.config_status_detail = QLabel(
            "Selecciona una empresa para consultar su configuración."
        )
        self.config_status_detail.setObjectName("muted")
        self.config_status_detail.setWordWrap(True)
        config_layout.addWidget(self.config_status_title)
        config_layout.addWidget(self.config_status_detail)
        root.addWidget(self.config_status_card)

        connection_group = QGroupBox("Estado de autenticación")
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

        self.auth_status_label = QLabel("●  Sin validar en esta sesión")
        self.auth_status_label.setStyleSheet(f"color: {MUTED}; font-weight: 700;")
        connection_form.addRow("Estado:", self.auth_status_label)

        self.token_type_label = QLabel("—")
        connection_form.addRow("Tipo de token:", self.token_type_label)

        self.expiration_label = QLabel("—")
        connection_form.addRow("Vigencia restante:", self.expiration_label)

        self.last_auth_label = QLabel("—")
        connection_form.addRow("Última autenticación:", self.last_auth_label)
        root.addWidget(connection_group)

        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        self.save_button = QPushButton("Guardar configuración")
        self.save_button.clicked.connect(self._save_configuration)
        self.test_button = QPushButton("Probar conexión")
        self.test_button.setObjectName("primaryButton")
        self.test_button.clicked.connect(self._test_connection)
        self.refresh_button = QPushButton("Actualizar empresas")
        self.refresh_button.clicked.connect(self._load_companies)
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.test_button)
        buttons.addWidget(self.refresh_button)
        root.addLayout(buttons)

        self.status_label = QLabel("Conecta con el backend para comenzar.")
        self.status_label.setObjectName("muted")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)
        root.addStretch()

    def _selected_empresa_id(self) -> int | None:
        value = self.company_combo.currentData()
        return int(value) if value is not None else None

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

    def _on_company_changed(self, _index: int):
        self.client_id_input.clear()
        self.usuario_sol_input.clear()
        self.clave_sol_input.clear()
        self.client_secret_input.clear()
        self.environment_combo.setCurrentIndex(0)
        self._has_sunat_config = False
        self._reset_authentication_status()

        empresa_id = self._selected_empresa_id()
        if empresa_id is None:
            self.config_status_title.setText("Sin empresa seleccionada")
            self.config_status_detail.setText(
                "Selecciona una empresa activa para continuar."
            )
            self.save_button.setText("Guardar configuración")
            self.save_button.setEnabled(False)
            self.test_button.setEnabled(False)
            return

        self.save_button.setEnabled(True)
        self.test_button.setEnabled(False)
        self.config_status_title.setText("Consultando configuración SUNAT...")
        self.config_status_detail.setText(
            "Verificando si esta empresa ya tiene credenciales registradas."
        )
        try:
            config = self.api.obtener_configuracion(empresa_id)
        except SunatApiError as error:
            self.config_status_title.setText("No se pudo consultar la configuración")
            self.config_status_detail.setText(str(error))
            self.status_label.setText(str(error))
            self.save_button.setEnabled(False)
            self.test_button.setEnabled(False)
            return

        if config is None:
            self._has_sunat_config = False
            self.save_button.setText("Guardar configuración")
            self.config_status_title.setText("○  Sin configuración SUNAT")
            self.config_status_title.setStyleSheet(f"color: {ORANGE}; font-weight: 700;")
            self.config_status_detail.setText(
                "Esta empresa todavía no tiene credenciales SUNAT guardadas."
            )
        else:
            self._has_sunat_config = True
            self.save_button.setText("Guardar configuración")
            self.environment_combo.setCurrentIndex(
                max(0, self.environment_combo.findData(config.get("ambiente")))
            )
            self.config_status_title.setText("✓  Configuración SUNAT existente")
            self.config_status_title.setStyleSheet(f"color: {GREEN}; font-weight: 700;")
            updated_at = config.get("fecha_actualizacion")
            updated_text = (
                updated_at.replace("T", " ")[:19]
                if updated_at
                else "fecha no disponible"
            )
            self.config_status_detail.setText(
                "La empresa ya tiene una configuración guardada. "
                "Client ID y ambiente se han cargado. Los secretos permanecen ocultos; "
                "deja sus campos vacíos para conservarlos. "
                f"Ambiente: {config.get('ambiente', 'no definido')}. "
                f"Última actualización: {updated_text}. "
                "Puedes probar la conexión o actualizar las credenciales."
            )

    def _reset_authentication_status(self):
        self.expiration_timer.stop()
        self._token_expires_at = None
        self._last_authentication = None
        self.auth_status_label.setText("●  Sin validar en esta sesión")
        self.auth_status_label.setStyleSheet(f"color: {MUTED}; font-weight: 700;")
        self.token_type_label.setText("—")
        self.expiration_label.setText("—")
        self.last_auth_label.setText("—")
        self.test_button.setText("Probar conexión")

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
        self._reset_authentication_status()
        self.save_button.setText("Actualizar configuración")
        self.config_status_title.setText("✓  Configuración SUNAT guardada")
        self.config_status_title.setStyleSheet(f"color: {GREEN}; font-weight: 700;")
        self.config_status_detail.setText(
            "Las credenciales están guardadas y cifradas en el backend. "
            "Puedes probar la conexión cuando quieras."
        )
        message = (
            "La configuración SUNAT se actualizó correctamente."
            if was_existing
            else "La configuración SUNAT se registró correctamente."
        )
        QMessageBox.information(self, "Configuración SUNAT", message)
        self.status_label.setText(message)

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
            self.auth_status_label.setText("●  Autenticación no validada")
            self.auth_status_label.setStyleSheet(f"color: {RED}; font-weight: 700;")
            self.status_label.setText(f"Conexión no validada: {error}")
            QMessageBox.warning(
                self, "No se pudo conectar con SUNAT", str(error)
            )
            return
        finally:
            self.test_button.setEnabled(True)

        expires_in = int(result["vigencia_segundos"])
        self._token_expires_at = monotonic() + expires_in
        self._last_authentication = datetime.now()
        self.auth_status_label.setText("●  Autenticación correcta · Token vigente")
        self.auth_status_label.setStyleSheet(f"color: {GREEN}; font-weight: 700;")
        self.token_type_label.setText(result.get("tipo_token", "Bearer"))
        self.last_auth_label.setText(
            self._last_authentication.strftime("%d/%m/%Y %H:%M:%S")
        )
        self.test_button.setText("Renovar token")
        self.expiration_timer.start()
        self._refresh_token_status()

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

    def _refresh_token_status(self):
        if self._token_expires_at is None:
            return
        remaining = max(0, int(self._token_expires_at - monotonic()))
        if remaining <= 0:
            self.expiration_timer.stop()
            self.auth_status_label.setText("●  Token vencido · Requiere renovar")
            self.auth_status_label.setStyleSheet(f"color: {ORANGE}; font-weight: 700;")
            self.expiration_label.setText("Vencido")
            self.test_button.setText("Renovar token")
            return

        minutes, seconds = divmod(remaining, 60)
        hours, minutes = divmod(minutes, 60)
        self.expiration_label.setText(
            f"{hours:02d}:{minutes:02d}:{seconds:02d}"
        )
