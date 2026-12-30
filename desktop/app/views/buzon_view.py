"""Acceso al Buzón SOL mediante el navegador del usuario.

No reutiliza el token SIRE para iniciar sesión web ni consume endpoints internos
de SUNAT. La autenticación y la consulta quedan en el portal oficial.
"""
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QVBoxLayout, QWidget


# Enlace publicado en la orientación oficial de SUNAT:
# https://orientacion.sunat.gob.pe/6619-08-buzon-electronico
BUZON_SOL_URL = "https://e-menu.sunat.gob.pe/cl-ti-itmenu/MenuInternet.htm?exe=buzon"
BUZON_AYUDA_URL = "https://buzon.sunat.gob.pe/"


class BuzonView(QWidget):
    def __init__(self, empresa_id: int, empresa_label: str, parent=None):
        super().__init__(parent)
        self.empresa_id = empresa_id

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 26, 28, 24)
        layout.setSpacing(16)

        title = QLabel("Buzón electrónico SUNAT")
        title.setObjectName("pageTitle")
        layout.addWidget(title)

        subtitle = QLabel(
            "Consulta notificaciones, comunicaciones y documentos de SUNAT "
            "en el portal oficial."
        )
        subtitle.setWordWrap(True)
        subtitle.setObjectName("subtitle")
        layout.addWidget(subtitle)

        panel = QFrame()
        panel.setObjectName("panel")
        content = QVBoxLayout(panel)
        content.setContentsMargins(18, 16, 18, 16)
        content.setSpacing(12)

        heading = QLabel("Acceso al Buzón SOL")
        heading.setStyleSheet("font-size: 12pt; font-weight: 750;")
        content.addWidget(heading)

        self.company_label = QLabel(f"Empresa de trabajo: {empresa_label}")
        self.company_label.setTextFormat(Qt.TextFormat.PlainText)
        self.company_label.setWordWrap(True)
        content.addWidget(self.company_label)

        instructions = QLabel(
            "1. Abre el buzón en tu navegador.\n"
            "2. Inicia sesión con las credenciales SOL de esta empresa, si se solicitan.\n"
            "3. Verifica el RUC de la sesión web antes de consultar o descargar documentos."
        )
        instructions.setWordWrap(True)
        content.addWidget(instructions)

        self.open_button = QPushButton("Abrir Buzón SOL")
        self.open_button.setObjectName("primary")
        self.open_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_button.clicked.connect(self._open_buzon)
        content.addWidget(self.open_button)

        self.help_button = QPushButton("Abrir página de ayuda de SUNAT")
        self.help_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.help_button.clicked.connect(self._open_help)
        content.addWidget(self.help_button)

        self.status_label = QLabel(
            "Consulta en el navegador; el buzón no se sincroniza con Syscontable."
        )
        self.status_label.setObjectName("muted")
        self.status_label.setWordWrap(True)
        content.addWidget(self.status_label)
        layout.addWidget(panel)

        note = QLabel(
            "La sesión del navegador es independiente de SIRE. Syscontable no "
            "transfiere credenciales ni tokens, no registra lecturas y no modifica "
            "mensajes. Al terminar, cierra también la sesión SOL en el navegador."
        )
        note.setObjectName("muted")
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch()

    def _open_buzon(self):
        self._open_url(BUZON_SOL_URL)

    def _open_help(self):
        self._open_url(BUZON_AYUDA_URL)

    def _open_url(self, url: str):
        if QDesktopServices.openUrl(QUrl(url)):
            self.status_label.setText(
                "Se solicitó abrir el sitio oficial. Continúa en tu navegador "
                "y verifica el RUC antes de revisar el buzón."
            )
        else:
            self.status_label.setText(
                "No se pudo abrir el navegador. Ingresa manualmente a "
                "https://buzon.sunat.gob.pe/."
            )
