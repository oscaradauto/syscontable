from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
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

from desktop.app.services.sunat_api_client import SunatApiClient, SunatApiError


APP_BG = "#0f1216"
CARD_BG = "#151a20"
CARD_BG_SOFT = "#181e25"
BORDER = "#2a323c"
TEXT = "#f0f2f5"
MUTED = "#8f9baa"
BLUE = "#4da6ff"


class EmpresasView(QWidget):
    """Administración de empresas registradas en Syscontable."""

    def __init__(self, parent=None, api_client: SunatApiClient | None = None):
        super().__init__(parent)
        self.api = api_client or SunatApiClient()
        self._selected_empresa_id: int | None = None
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
            QGroupBox {{
                background-color: {CARD_BG};
                border: 1px solid {BORDER};
                border-radius: 12px;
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
            QLabel#muted {{
                color: {MUTED};
                background: transparent;
            }}
            QLineEdit {{
                background-color: {CARD_BG_SOFT};
                border: 1px solid {BORDER};
                border-radius: 8px;
                padding: 9px 10px;
                min-height: 20px;
            }}
            QLineEdit:focus {{
                border: 1px solid {BLUE};
            }}
            QTableWidget {{
                background-color: {CARD_BG};
                alternate-background-color: {CARD_BG_SOFT};
                gridline-color: {BORDER};
                border: 1px solid {BORDER};
                border-radius: 8px;
                selection-background-color: #263d54;
                selection-color: {TEXT};
            }}
            QHeaderView::section {{
                background-color: {CARD_BG_SOFT};
                color: {TEXT};
                border: none;
                border-bottom: 1px solid {BORDER};
                padding: 8px;
                font-weight: 700;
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
                color: #687584;
                background-color: #1b2026;
                border-color: {BORDER};
            }}
            QPushButton#primaryButton {{
                background-color: {BLUE};
                color: white;
                border: none;
                font-weight: 750;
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
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)
        scroll.setWidget(content)
        outer.addWidget(scroll)

        title = QLabel("Administración de empresas")
        title.setObjectName("pageTitle")
        root.addWidget(title)

        table_group = QGroupBox("Empresas registradas")
        table_layout = QVBoxLayout(table_group)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["RUC", "Razón social", "Nombre comercial", "Estado", "ID"]
        )
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setColumnHidden(4, True)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        table_layout.addWidget(self.table)
        table_buttons = QHBoxLayout()
        self.refresh_button = QPushButton("Actualizar lista")
        self.refresh_button.clicked.connect(self._load_companies)
        self.deactivate_button = QPushButton("Desactivar empresa")
        self.deactivate_button.setEnabled(False)
        self.deactivate_button.clicked.connect(self._deactivate_company)
        self.activate_button = QPushButton("Activar empresa")
        self.activate_button.setEnabled(False)
        self.activate_button.clicked.connect(self._activate_company)
        table_buttons.addWidget(self.refresh_button)
        table_buttons.addStretch()
        table_buttons.addWidget(self.activate_button)
        table_buttons.addWidget(self.deactivate_button)
        table_layout.addLayout(table_buttons)
        root.addWidget(table_group)

        form_group = QGroupBox("Datos de la empresa")
        form = QFormLayout(form_group)
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(10)
        self.ruc_input = QLineEdit()
        self.ruc_input.setMaxLength(11)
        self.ruc_input.setPlaceholderText("RUC de 11 dígitos")
        form.addRow("RUC *:", self.ruc_input)
        self.razon_social_input = QLineEdit()
        self.razon_social_input.setMaxLength(200)
        form.addRow("Razón social *:", self.razon_social_input)
        self.nombre_comercial_input = QLineEdit()
        self.nombre_comercial_input.setMaxLength(200)
        form.addRow("Nombre comercial *:", self.nombre_comercial_input)
        self.direccion_input = QLineEdit()
        self.direccion_input.setMaxLength(250)
        form.addRow("Dirección *:", self.direccion_input)
        self.email_input = QLineEdit()
        form.addRow("Correo electrónico *:", self.email_input)
        self.telefono_input = QLineEdit()
        self.telefono_input.setMaxLength(20)
        form.addRow("Teléfono *:", self.telefono_input)
        root.addWidget(form_group)

        actions = QHBoxLayout()
        self.new_button = QPushButton("Nueva empresa")
        self.new_button.clicked.connect(self._clear_form)
        self.save_button = QPushButton("Guardar empresa")
        self.save_button.setObjectName("primaryButton")
        self.save_button.clicked.connect(self._save_company)
        actions.addWidget(self.new_button)
        actions.addStretch()
        actions.addWidget(self.save_button)
        root.addLayout(actions)

        self.status_label = QLabel("")
        self.status_label.setObjectName("muted")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)
        root.addStretch()

    def _load_companies(self):
        self.refresh_button.setEnabled(False)
        self.status_label.setText("Cargando empresas...")
        try:
            companies = self.api.listar_todas_empresas()
        except SunatApiError as error:
            self.status_label.setText(f"No se pudo cargar la lista: {error}")
            self.refresh_button.setEnabled(True)
            return
        finally:
            self.refresh_button.setEnabled(True)

        self.table.setRowCount(0)
        for company in companies:
            row = self.table.rowCount()
            self.table.insertRow(row)
            values = [
                company.get("ruc", ""),
                company.get("razon_social", ""),
                company.get("nombre_comercial") or "",
                "Activa" if company.get("activo") else "Inactiva",
                str(company.get("id", "")),
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column == 4:
                    item.setData(Qt.ItemDataRole.UserRole, company)
                self.table.setItem(row, column, item)
        self._clear_form()
        self.status_label.setText(
            f"Se encontraron {len(companies)} empresa(s)."
        )

    def _on_selection_changed(self):
        selected = self.table.selectionModel().selectedRows()
        if not selected:
            self.deactivate_button.setEnabled(False)
            self.activate_button.setEnabled(False)
            return
        row = selected[0].row()
        company = self.table.item(row, 4).data(Qt.ItemDataRole.UserRole)
        self._selected_empresa_id = int(company["id"])
        self.ruc_input.setText(company.get("ruc") or "")
        self.razon_social_input.setText(company.get("razon_social") or "")
        self.nombre_comercial_input.setText(company.get("nombre_comercial") or "")
        self.direccion_input.setText(company.get("direccion") or "")
        self.email_input.setText(company.get("email") or "")
        self.telefono_input.setText(company.get("telefono") or "")
        self.ruc_input.setEnabled(False)
        is_active = bool(company.get("activo"))
        self.deactivate_button.setEnabled(is_active)
        self.activate_button.setEnabled(not is_active)
        self.save_button.setText("Guardar cambios")

    def _clear_form(self):
        self.table.clearSelection()
        self._selected_empresa_id = None
        for field in (
            self.ruc_input,
            self.razon_social_input,
            self.nombre_comercial_input,
            self.direccion_input,
            self.email_input,
            self.telefono_input,
        ):
            field.clear()
        self.ruc_input.setEnabled(True)
        self.deactivate_button.setEnabled(False)
        self.activate_button.setEnabled(False)
        self.save_button.setText("Guardar empresa")

    def _company_payload(self) -> dict:
        return {
            "ruc": self.ruc_input.text().strip(),
            "razon_social": self.razon_social_input.text().strip(),
            "nombre_comercial": self.nombre_comercial_input.text().strip() or None,
            "direccion": self.direccion_input.text().strip() or None,
            "email": self.email_input.text().strip() or None,
            "telefono": self.telefono_input.text().strip() or None,
        }

    def _save_company(self):
        data = self._company_payload()
        campos_obligatorios = {
            "RUC": data["ruc"],
            "razón social": data["razon_social"],
            "nombre comercial": data["nombre_comercial"],
            "dirección": data["direccion"],
            "correo electrónico": data["email"],
            "teléfono": data["telefono"],
        }
        faltantes = [
            nombre for nombre, valor in campos_obligatorios.items()
            if not valor
        ]
        if faltantes:
            QMessageBox.warning(
                self,
                "Datos obligatorios",
                "Completa los siguientes campos obligatorios: "
                + ", ".join(faltantes)
                + ".",
            )
            return
        try:
            if self._selected_empresa_id is None:
                self.api.crear_empresa(data)
                message = "La empresa se registró correctamente."
            else:
                self.api.actualizar_empresa(self._selected_empresa_id, data)
                message = "Los datos de la empresa se actualizaron correctamente."
        except SunatApiError as error:
            QMessageBox.critical(self, "No se pudo guardar", str(error))
            self.status_label.setText(f"Error: {error}")
            return

        self._load_companies()
        self.status_label.setText(message)
        QMessageBox.information(self, "Administración de empresas", message)

    def _deactivate_company(self):
        if self._selected_empresa_id is None:
            return
        answer = QMessageBox.question(
            self,
            "Confirmar desactivación",
            "¿Deseas desactivar esta empresa? No aparecerá en el selector "
            "de empresas activas de SUNAT.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.api.desactivar_empresa(self._selected_empresa_id)
        except SunatApiError as error:
            QMessageBox.critical(self, "No se pudo desactivar", str(error))
            self.status_label.setText(f"Error: {error}")
            return
        self._load_companies()
        self.status_label.setText("La empresa se desactivó correctamente.")
        QMessageBox.information(
            self,
            "Administración de empresas",
            "La empresa se desactivó correctamente.",
        )

    def _activate_company(self):
        if self._selected_empresa_id is None:
            return
        answer = QMessageBox.question(
            self,
            "Confirmar activación",
            "¿Deseas activar esta empresa? Volverá a aparecer en el selector "
            "de empresas de Conexion SUNAT.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.api.activar_empresa(self._selected_empresa_id)
        except SunatApiError as error:
            QMessageBox.critical(self, "No se pudo activar", str(error))
            self.status_label.setText(f"Error: {error}")
            return
        self._load_companies()
        self.status_label.setText("La empresa se activó correctamente.")
        QMessageBox.information(
            self,
            "Administración de empresas",
            "La empresa se activó correctamente.",
        )
