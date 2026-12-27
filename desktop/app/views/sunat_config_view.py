from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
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


class SunatConfigView(QWidget):
    """Pantalla de configuración y prueba de conexión SUNAT."""

    def __init__(self, parent=None, api_client: SunatApiClient | None = None):
        super().__init__(parent)
        self.api = api_client or SunatApiClient()
        self.setWindowTitle("Syscontable - Configuración SUNAT")
        self.resize(720, 620)
        self._build_ui()
        self._load_companies()

    def _build_ui(self):
        root = QVBoxLayout(self)

        title = QLabel("Configuración de conexión SUNAT")
        title.setStyleSheet("font-size: 20px; font-weight: 600;")
        root.addWidget(title)

        subtitle = QLabel(
            "Registra las credenciales de cada empresa. "
            "Los secretos se envían al backend para almacenarse cifrados."
        )
        subtitle.setWordWrap(True)
        root.addWidget(subtitle)

        company_group = QGroupBox("Empresa")
        company_form = QFormLayout(company_group)
        self.company_combo = QComboBox()
        self.company_combo.currentIndexChanged.connect(
            self._on_company_changed
        )
        company_form.addRow("Empresa activa:", self.company_combo)
        root.addWidget(company_group)

        credentials_group = QGroupBox("Credenciales de API SUNAT")
        credentials_form = QFormLayout(credentials_group)

        self.client_id_input = QLineEdit()
        self.client_id_input.setPlaceholderText("Client ID generado en SOL")
        credentials_form.addRow("Client ID:", self.client_id_input)

        self.usuario_sol_input = QLineEdit()
        self.usuario_sol_input.setPlaceholderText("Usuario SOL")
        credentials_form.addRow("Usuario SOL:", self.usuario_sol_input)

        self.clave_sol_input = QLineEdit()
        self.clave_sol_input.setEchoMode(QLineEdit.Password)
        self.clave_sol_input.setPlaceholderText("Clave SOL")
        credentials_form.addRow("Clave SOL:", self.clave_sol_input)

        self.client_secret_input = QLineEdit()
        self.client_secret_input.setEchoMode(QLineEdit.Password)
        self.client_secret_input.setPlaceholderText("Client Secret")
        credentials_form.addRow("Client Secret:", self.client_secret_input)

        self.environment_combo = QComboBox()
        self.environment_combo.addItem("Producción", "produccion")
        self.environment_combo.addItem("Beta", "beta")
        credentials_form.addRow("Ambiente:", self.environment_combo)
        root.addWidget(credentials_group)

        help_text = QLabel(
            "Por seguridad, Syscontable nunca muestra las credenciales "
            "guardadas. Para actualizar la configuración, vuelve a "
            "ingresar los cuatro valores."
        )
        help_text.setWordWrap(True)
        help_text.setStyleSheet("color: #666;")
        root.addWidget(help_text)

        connection_group = QGroupBox("Probar autenticación")
        connection_form = QFormLayout(connection_group)
        self.service_combo = QComboBox()
        self.service_combo.addItem("SIRE - RVIE / RCE", "sire")
        self.service_combo.addItem("GRE - Guías de remisión", "gre")
        self.service_combo.addItem(
            "Consulta integrada de validez CPE",
            "consulta_cpe",
        )
        connection_form.addRow("Servicio:", self.service_combo)
        root.addWidget(connection_group)

        buttons = QHBoxLayout()
        self.save_button = QPushButton("Guardar configuración")
        self.save_button.clicked.connect(self._save_configuration)
        self.test_button = QPushButton("Probar conexión")
        self.test_button.clicked.connect(self._test_connection)
        self.refresh_button = QPushButton("Actualizar empresas")
        self.refresh_button.clicked.connect(self._load_companies)
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.test_button)
        buttons.addWidget(self.refresh_button)
        root.addLayout(buttons)

        self.status_label = QLabel("Conecta con el backend para comenzar.")
        self.status_label.setWordWrap(True)
        self.status_label.setAlignment(
            Qt.AlignLeft | Qt.AlignVCenter
        )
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
            label = (
                f"{company['ruc']} - {company['razon_social']}"
            )
            self.company_combo.addItem(label, company["id"])
        self.company_combo.blockSignals(False)

        self.status_label.setText(
            f"Se cargaron {len(companies)} empresa(s) activa(s)."
            if companies
            else "No hay empresas activas registradas."
        )

    def _on_company_changed(self, _index: int):
        self.client_id_input.clear()
        self.usuario_sol_input.clear()
        self.clave_sol_input.clear()
        self.client_secret_input.clear()
        self.environment_combo.setCurrentIndex(0)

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
            "usuario_sol": self.usuario_sol_input.text().strip(),
            "clave_sol": self.clave_sol_input.text(),
            "client_secret": self.client_secret_input.text(),
        }
        if not all(values.values()):
            QMessageBox.warning(
                self, "Datos incompletos",
                "Completa Client ID, Usuario SOL, Clave SOL y Client Secret.",
            )
            return

        values["ambiente"] = self.environment_combo.currentData()
        self.save_button.setEnabled(False)
        try:
            self.api.guardar_configuracion(empresa_id, values)
        except SunatApiError as error:
            self.status_label.setText(f"No se pudo guardar: {error}")
            QMessageBox.critical(self, "Error al guardar", str(error))
            return
        finally:
            self.save_button.setEnabled(True)

        self.clave_sol_input.clear()
        self.client_secret_input.clear()
        self.status_label.setText(
            "Configuración SUNAT guardada. Los secretos fueron enviados "
            "al backend para su cifrado."
        )
        QMessageBox.information(
            self, "Configuración guardada",
            "La configuración SUNAT se guardó correctamente.",
        )

    def _test_connection(self):
        empresa_id = self._selected_empresa_id()
        if empresa_id is None:
            QMessageBox.warning(
                self, "Empresa requerida",
                "Selecciona una empresa activa.",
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
            f"Autenticación correcta. Servicio: {result['servicio']}. "
            f"Vigencia del token: {result['vigencia_segundos']} segundos."
        )
        QMessageBox.information(
            self, "Conexión SUNAT correcta",
            "SUNAT aceptó la autenticación y emitió un token. "
            "Syscontable no muestra ni almacena el token en el escritorio.",
        )
