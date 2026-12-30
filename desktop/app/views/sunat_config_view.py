from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from desktop.app.views.sunat_workspace_view import SunatWorkspaceView
from desktop.app.services.credential_file import (
    Credentials, CredentialFileError, find_credentials, update_credentials,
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

    session_changed = Signal(bool)

    def __init__(self, parent=None, api_client: SunatApiClient | None = None):
        super().__init__(parent)
        self.api = api_client or SunatApiClient()
        self._has_sunat_config = False
        self._config_activa = False
        self._configuration_loaded = False
        self._credentials_file = None
        self.setWindowTitle("Syscontable v1.0 - Conexión SUNAT")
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
        self.stack = QStackedWidget()
        outer_layout.addWidget(self.stack)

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
        self.connection_page = QWidget()
        connection_layout = QVBoxLayout(self.connection_page)
        connection_layout.setContentsMargins(0, 0, 0, 0)
        connection_layout.addWidget(scroll_area)
        self.stack.addWidget(self.connection_page)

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
        company_row = QHBoxLayout()
        company_row.addWidget(self.company_combo, 1)
        self.refresh_button = QPushButton("Actualizar lista")
        self.refresh_button.clicked.connect(self.refresh_companies)
        company_row.addWidget(self.refresh_button)
        company_form.addRow("Empresa activa:", company_row)
        root.addWidget(company_group)

        credentials_group = QGroupBox("Credenciales de API SUNAT")
        credentials_form = QFormLayout(credentials_group)
        credentials_form.setHorizontalSpacing(16)
        credentials_form.setVerticalSpacing(12)

        self.client_id_input = QLineEdit()
        self.client_id_input.setPlaceholderText("Client ID de la aplicación SUNAT")
        credentials_form.addRow("Client ID:", self.client_id_input)

        self.client_secret_input = QLineEdit()
        self.client_secret_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.client_secret_input.setPlaceholderText("Ingresa tu Client Secret al conectar")
        credentials_form.addRow("Client Secret:", self.client_secret_input)

        self.usuario_sol_input = QLineEdit()
        self.usuario_sol_input.setPlaceholderText("Ingresa tu Usuario SOL al conectar")
        credentials_form.addRow("Usuario SOL:", self.usuario_sol_input)

        self.clave_sol_input = QLineEdit()
        self.clave_sol_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.clave_sol_input.setPlaceholderText("Ingresa tu Clave SOL al conectar")
        credentials_form.addRow("Clave SOL:", self.clave_sol_input)

        self.environment_combo = QComboBox()
        self.environment_combo.addItem("Producción (API oficial SUNAT)", "produccion")
        credentials_form.addRow("Ambiente:", self.environment_combo)
        file_row = QHBoxLayout()
        self.load_credentials_button = QPushButton("Cargar credenciales")
        self.load_credentials_button.clicked.connect(self._load_credentials_from_file)
        file_row.addWidget(self.load_credentials_button)
        self.update_credentials_check = QCheckBox("Actualizar archivo al conectar")
        self.update_credentials_check.setToolTip(
            "Solo tras autenticación exitosa. El archivo contiene credenciales sin cifrar.")
        file_row.addWidget(self.update_credentials_check)
        file_row.addStretch()
        credentials_form.addRow(file_row)
        root.addWidget(credentials_group)

        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        self.save_button = QPushButton("Guardar configuración")
        self.save_button.clicked.connect(self._save_configuration)
        self.test_button = QPushButton("Conectar SUNAT")
        self.test_button.setObjectName("primaryButton")
        self.test_button.clicked.connect(self._test_connection)
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.test_button)
        root.addLayout(buttons)

        self.status_label = QLabel("Conecta con el backend para comenzar.")
        self.status_label.setObjectName("muted")
        self.status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)
        root.addStretch()

    def _selected_empresa_id(self) -> int | None:
        value = self.company_combo.currentData()
        return int(value) if value is not None else None

    def refresh_companies(self):
        """Actualiza el selector al volver a la pestaña SUNAT."""
        if self.stack.currentWidget() is self.connection_page:
            self._load_companies()

    def _load_companies(self):
        previous = self._selected_empresa_id()
        self.refresh_button.setEnabled(False)
        self.status_label.setText("Consultando empresas...")
        try:
            companies = self.api.listar_empresas()
            if not isinstance(companies, list):
                raise SunatApiError("La API no devolvió una lista de empresas.")
            companies = [company for company in companies if company.get("activo", True)]
            error_message = None
        except SunatApiError as error:
            companies = []
            error_message = f"No se pudo cargar la lista de empresas: {error}"
        finally:
            self.refresh_button.setEnabled(True)

        self.company_combo.blockSignals(True)
        self.company_combo.clear()
        for company in companies:
            label = f"{company['ruc']}  ·  {company['razon_social']}"
            self.company_combo.addItem(label, company["id"])
            self.company_combo.setItemData(self.company_combo.count() - 1, str(company["ruc"]),
                                           Qt.ItemDataRole.UserRole + 1)
        self.company_combo.setCurrentIndex(
            max(0, self.company_combo.findData(previous)) if companies else -1
        )
        self.company_combo.blockSignals(False)

        self._on_company_changed(self.company_combo.currentIndex())
        if error_message:
            self.status_label.setText(error_message)
        elif not companies:
            self.status_label.setText(
                "No hay empresas activas en la base de datos de la API. "
                "Revisa Configuración y la base de datos del backend, "
                "o pulsa Actualizar lista."
            )

    def _update_connection_buttons(self):
        empresa = self._selected_empresa_id() is not None
        self.save_button.setEnabled(empresa and (
            not self._has_sunat_config or not self._config_activa
            or not self.client_id_input.isReadOnly()))
        self.test_button.setEnabled(empresa and self._has_sunat_config
            and self._config_activa and bool(self.client_id_input.text().strip()))
        self.load_credentials_button.setEnabled(empresa and self._configuration_loaded)
        self.update_credentials_check.setEnabled(empresa and self._configuration_loaded)

    def _clear_credentials(self):
        self.client_secret_input.clear()
        self.usuario_sol_input.clear()
        self.clave_sol_input.clear()

    def _apply_configuration(self, config: dict):
        self._has_sunat_config = True
        self._config_activa = config.get("activo") is True
        self.client_id_input.setText(config.get("client_id") or "")
        self.client_id_input.setReadOnly(bool(self.client_id_input.text()))
        self.environment_combo.setCurrentIndex(
            max(0, self.environment_combo.findData(config.get("ambiente"))))
        self._clear_credentials()
        self._update_connection_buttons()
        if not self._config_activa:
            self.status_label.setText("La configuración está inactiva. Guárdala antes de conectar.")
        elif not self.client_id_input.text():
            self.status_label.setText("Falta el Client ID. Completa y guarda la configuración.")
        else:
            self.status_label.clear()
            self.client_secret_input.setFocus()

    def _on_company_changed(self, _index: int):
        self._configuration_loaded = False
        self.update_credentials_check.setChecked(False)
        self.client_id_input.clear()
        self.client_id_input.setReadOnly(False)
        self._clear_credentials()
        self.environment_combo.setCurrentIndex(0)
        self._has_sunat_config = False
        self._config_activa = False
        self._update_connection_buttons()

        empresa_id = self._selected_empresa_id()
        if empresa_id is None:
            self.status_label.setText("Selecciona una empresa activa para continuar.")
            return

        self.status_label.clear()
        try:
            config = self.api.obtener_configuracion(empresa_id)
        except SunatApiError as error:
            self.status_label.setText(f"No se pudo consultar la configuración: {error}")
            self.save_button.setEnabled(False)
            self.test_button.setEnabled(False)
            return

        self._configuration_loaded = True
        self._update_connection_buttons()
        if config is None:
            self.status_label.setText("Empresa sin configuración SUNAT. Completa Client ID y Client Secret y guarda.")
        else:
            self._apply_configuration(config)

    def _selected_ruc(self):
        return self.company_combo.currentData(Qt.ItemDataRole.UserRole + 1) or ""

    def _choose_credentials_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Seleccionar archivo local de credenciales",
            str(self._credentials_file) if self._credentials_file else str(Path.home()),
            "Archivo de credenciales (*.txt *.tsv);;Todos los archivos (*)")
        return Path(path) if path else None

    def _load_credentials_from_file(self):
        if not self._configuration_loaded or self._selected_empresa_id() is None:
            return
        path = self._choose_credentials_file()
        if path is None:
            return
        self._clear_credentials()
        self.update_credentials_check.setChecked(False)
        # Un archivo rechazado no debe quedar seleccionado para posteriores escrituras.
        self._credentials_file = None
        try:
            item = find_credentials(path, self._selected_ruc())
        except CredentialFileError as error:
            self.status_label.setText(str(error))
            QMessageBox.warning(self, "Cargar credenciales", str(error))
            return
        self._credentials_file = path
        if item is None:
            self.status_label.setText(
                "No hay credenciales para este RUC en el archivo. Ingresa los datos manualmente "
                "y marca Actualizar archivo al conectar para incorporarlos después de autenticar.")
            return
        client_id = self.client_id_input.text().strip()
        if client_id and client_id.lower() != item.client_id.lower():
            self.status_label.setText("El Client ID del archivo no coincide con el de la empresa. No se cargaron los secretos.")
            return
        if not client_id and not self.client_id_input.isReadOnly():
            self.client_id_input.setText(item.client_id)
        self.client_secret_input.setText(item.client_secret)
        self.usuario_sol_input.setText(item.usuario_sol)
        self.clave_sol_input.setText(item.clave_sol)
        self.status_label.setText(
            "Credenciales cargadas para la empresa seleccionada. "
            + ("Guarda la configuración antes de conectar." if not self._has_sunat_config or not self._config_activa
               else "Pulsa Conectar SUNAT."))
        self._update_connection_buttons()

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
            "client_secret": self.client_secret_input.text(),
        }
        if not values["client_id"] or not values["client_secret"].strip():
            QMessageBox.warning(
                self, "Datos incompletos",
                "Para configurar SUNAT ingresa el Client ID y el Client Secret. "
                "El Usuario SOL y la Clave SOL se solicitarán al conectar.",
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

        pending = None
        if self.update_credentials_check.isChecked() and self.usuario_sol_input.text().strip() and self.clave_sol_input.text().strip():
            pending = (self.usuario_sol_input.text(), self.clave_sol_input.text(), values["client_secret"])
        values["ambiente"] = self.environment_combo.currentData()
        self.save_button.setEnabled(False)
        self.status_label.setText("Guardando configuración SUNAT...")
        try:
            config = self.api.guardar_configuracion(empresa_id, values)
        except SunatApiError as error:
            self.status_label.setText(f"No se pudo guardar: {error}")
            QMessageBox.critical(self, "Error al guardar", str(error))
            return
        finally:
            self._update_connection_buttons()

        self._apply_configuration(config)
        if pending is not None and self.client_id_input.text().lower() == values["client_id"].lower():
            self.usuario_sol_input.setText(pending[0])
            self.clave_sol_input.setText(pending[1])
            self.client_secret_input.setText(pending[2])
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

        if not self._has_sunat_config or not self._config_activa:
            QMessageBox.warning(
                self,
                "Configuración requerida",
                "Primero guarda la configuración SUNAT de esta empresa.",
            )
            return

        usuario_sol = self.usuario_sol_input.text().strip()
        clave_sol = self.clave_sol_input.text()
        client_secret = self.client_secret_input.text()
        if not usuario_sol or not clave_sol.strip() or not client_secret.strip():
            QMessageBox.warning(
                self,
                "Credenciales requeridas",
                "Ingresa Client Secret, Usuario SOL y Clave SOL para conectar.",
            )
            return

        client_id = self.client_id_input.text().strip()
        if not client_id:
            QMessageBox.warning(
                self,
                "Client ID requerido",
                "La configuración no tiene un Client ID. Completa y guarda "
                "la configuración antes de conectar.",
            )
            return

        file_update = None
        if self.update_credentials_check.isChecked():
            path = self._credentials_file or self._choose_credentials_file()
            if path is None:
                self.status_label.setText("No se seleccionó el archivo. Elige un archivo o desmarca la actualización.")
                return
            try:
                # Validate the existing file before any attempt to change it.
                find_credentials(path, self._selected_ruc())
                item = Credentials(self._selected_ruc(), usuario_sol, clave_sol, client_id, client_secret)
            except CredentialFileError as error:
                self.status_label.setText(str(error))
                QMessageBox.warning(self, "Actualizar archivo de credenciales", str(error))
                return
            self._credentials_file = path
            answer = QMessageBox.question(
                self, "Actualizar archivo de credenciales",
                f"Si SUNAT autentica correctamente, se guardarán los datos de esta empresa en:\n{path}\n\n"
                "El archivo contiene credenciales en texto sin cifrar. Guárdalo en una carpeta privada.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            file_update = (path, item)

        self.test_button.setEnabled(False)
        self.save_button.setEnabled(False)
        self.load_credentials_button.setEnabled(False)
        self.update_credentials_check.setEnabled(False)
        self.status_label.setText("Validando credenciales y conectando con SUNAT...")
        try:
            # Las tres credenciales se ingresan manualmente o desde el archivo local.
            result = self.api.probar_conexion(
                empresa_id,
                "sire",
                {
                    "client_secret": client_secret,
                    "usuario_sol": usuario_sol,
                    "clave_sol": clave_sol,
                },
            )
            self._clear_credentials()
        except SunatApiError as error:
            self._clear_credentials()
            self.status_label.setText(f"Conexión no validada: {error}")
            QMessageBox.warning(
                self, "No se pudo conectar con SUNAT", str(error)
            )
            return
        finally:
            self._update_connection_buttons()

        if file_update is not None:
            try:
                changed = update_credentials(*file_update)
            except CredentialFileError as error:
                QMessageBox.warning(self, "SUNAT conectado",
                                    f"La autenticación fue exitosa, pero no se actualizó el archivo local. {error}")
            else:
                if changed:
                    QMessageBox.information(self, "Credenciales actualizadas",
                                            "SUNAT autenticó correctamente. Se actualizó únicamente la empresa seleccionada.")
        self.update_credentials_check.setChecked(False)
        self.status_label.setText(
            f"SUNAT autenticó correctamente el servicio {result['servicio']} "
            f"en ambiente {result['ambiente']}."
        )
        empresa_label = self.company_combo.currentText()
        if hasattr(self, "workspace"):
            self.workspace.buzon_view.close_session()
            self.stack.removeWidget(self.workspace)
            self.workspace.deleteLater()
        self.workspace = SunatWorkspaceView(
            empresa_id=empresa_id,
            empresa_label=empresa_label,
            api_client=self.api,
            on_logout=self._return_to_connection,
        )
        # Solo tras autenticación SIRE válida; se conservan usuario y clave SOL
        # temporalmente para un único acceso web explícito de este RUC.
        self.workspace.buzon_view.set_session_credentials(
            self._selected_ruc(), usuario_sol, clave_sol
        )
        self.stack.addWidget(self.workspace)
        self.stack.setCurrentWidget(self.workspace)
        self.session_changed.emit(True)

    def _return_to_connection(self):
        self.stack.setCurrentWidget(self.connection_page)
        if hasattr(self, "workspace"):
            self.workspace.buzon_view.close_session()
            self.stack.removeWidget(self.workspace)
            self.workspace.deleteLater()
            del self.workspace
        self.refresh_companies()
        self.session_changed.emit(False)
