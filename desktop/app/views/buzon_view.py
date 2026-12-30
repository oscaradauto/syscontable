"""Acceso integrado al portal oficial; sesión web independiente de SIRE."""
import re
from time import monotonic

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from desktop.app.services.buzon_portal import BUZON_SOL_URL, BUZON_AYUDA_URL
from desktop.app.views.buzon_web import BuzonWeb
from desktop.app.views.buzon_inbox_dialog import BuzonInboxDialog

# Solamente en memoria, para un intento explícito de completar el login SOL.
SOL_CREDENTIAL_TTL = 15 * 60


class BuzonView(QWidget):
    def __init__(self, empresa_id: int, empresa_label: str, parent=None):
        super().__init__(parent)
        self.empresa_id = empresa_id
        self._ruc = empresa_label.split("·", 1)[0].strip()
        self._pending = None
        self._expires_at = 0.0
        self._portal = None
        self._inbox = None
        self._filling = False
        self._expiry_timer = QTimer(self)
        self._expiry_timer.setSingleShot(True)
        self._expiry_timer.timeout.connect(self._expire_credentials)
        QApplication.instance().aboutToQuit.connect(self.close_session)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 26, 28, 24)
        layout.setSpacing(12)

        title = QLabel("Buzón electrónico SUNAT")
        title.setObjectName("pageTitle")
        layout.addWidget(title)

        self.company_label = QLabel(f"Empresa de trabajo: {empresa_label}")
        self.company_label.setTextFormat(Qt.TextFormat.PlainText)
        self.company_label.setWordWrap(True)
        layout.addWidget(self.company_label)

        panel = QFrame()
        panel.setObjectName("panel")
        content = QVBoxLayout(panel)
        content.setContentsMargins(12, 12, 12, 12)
        content.setSpacing(8)
        row = QHBoxLayout()
        self.open_button = QPushButton("Abrir Buzón SOL")
        self.open_button.setObjectName("primary")
        self.open_button.clicked.connect(self._open_buzon)
        row.addWidget(self.open_button)

        self.fill_button = QPushButton("Completar acceso SOL")
        self.fill_button.setEnabled(False)
        self.fill_button.clicked.connect(self._fill_login)
        row.addWidget(self.fill_button)

        self.inbox_button = QPushButton("Consultar bandeja")
        self.inbox_button.setEnabled(False)
        self.inbox_button.clicked.connect(self._open_inbox)
        row.addWidget(self.inbox_button)

        self.back_button = QPushButton("Atrás")
        self.back_button.setEnabled(False)
        self.back_button.clicked.connect(self._back)
        row.addWidget(self.back_button)
        self.reload_button = QPushButton("Actualizar")
        self.reload_button.setEnabled(False)
        self.reload_button.clicked.connect(self._reload)
        row.addWidget(self.reload_button)
        self.close_button = QPushButton("Cerrar visor")
        self.close_button.setEnabled(False)
        self.close_button.clicked.connect(self._close_web)
        row.addWidget(self.close_button)
        row.addStretch()
        content.addLayout(row)

        alternatives = QHBoxLayout()
        self.external_button = QPushButton("Abrir en navegador externo")
        self.external_button.clicked.connect(lambda: self._open_url(BUZON_SOL_URL))
        alternatives.addWidget(self.external_button)
        self.help_button = QPushButton("Ayuda oficial SUNAT")
        self.help_button.clicked.connect(lambda: self._open_url(BUZON_AYUDA_URL))
        alternatives.addWidget(self.help_button)
        alternatives.addStretch()
        content.addLayout(alternatives)

        self.status_label = QLabel(
            "Abre el portal dentro de Syscontable. El acceso SOL es independiente de SIRE."
        )
        self.status_label.setObjectName("muted")
        self.status_label.setWordWrap(True)
        content.addWidget(self.status_label)

        note = QLabel(
            "Verifica el RUC que muestra SUNAT. La sesión web es privada y temporal; "
            "Consulta bandeja muestra el listado sin guardar datos en MySQL. "
            "Abrir un detalle en el portal puede afectar su estado de lectura. Usa Salir en SUNAT "
            "para cerrar la sesión del servidor."
        )
        note.setObjectName("muted")
        note.setWordWrap(True)
        content.addWidget(note)
        layout.addWidget(panel)
        self.portal_layout = QVBoxLayout()
        self.portal_layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(self.portal_layout, 1)

    def set_session_credentials(self, ruc, usuario_sol, clave_sol):
        """Recibe los datos ya validados de la empresa activa, nunca Client Secret."""
        self._forget_credentials()
        if (ruc != self._ruc or not re.fullmatch(r"[0-9]{11}", ruc or "")
                or not usuario_sol.strip() or not clave_sol.strip()):
            return
        self._pending = (ruc, usuario_sol, clave_sol)
        self._expires_at = monotonic() + SOL_CREDENTIAL_TTL
        self._expiry_timer.start(SOL_CREDENTIAL_TTL * 1000)
        self._update_fill()
        self.status_label.setText(
            "Credenciales SOL disponibles temporalmente. Abre el buzón y pulsa "
            "Completar acceso SOL cuando aparezca el formulario oficial."
        )

    def _forget_credentials(self):
        self._pending = None
        self._expires_at = 0.0
        self._expiry_timer.stop()

    def _expire_credentials(self):
        self._forget_credentials()
        self._update_fill()
        if self._portal is None or self._portal.is_login():
            self.status_label.setText(
                "Los datos temporales de acceso expiraron. Puedes iniciar sesión "
                "manualmente en SUNAT o volver a conectar la empresa."
            )

    def _update_fill(self):
        active = self._pending is not None and monotonic() < self._expires_at
        self.fill_button.setEnabled(bool(
            active and self._portal is not None and self._portal.is_login() and not self._filling
        ))

    def _open_buzon(self):
        if self._portal is None:
            self._portal = BuzonWeb(self)
            self.portal_layout.addWidget(self._portal)
            self._portal.url_changed.connect(self._portal_navigated)
            self._portal.loaded.connect(self._page_loaded)
            self._portal.message.connect(self.status_label.setText)
        self.status_label.setText("Abriendo el portal oficial de SUNAT...")
        self.open_button.setEnabled(False)
        for button in (self.back_button, self.reload_button, self.close_button):
            button.setEnabled(True)
        self._portal.open_portal()

    def _page_loaded(self, success):
        if self._portal is None:
            return
        if not success:
            self.status_label.setText(
                "No se completó la carga. Prueba Actualizar o el acceso externo oficial."
            )
        elif self._portal.is_login():
            pending = self._pending is not None and monotonic() < self._expires_at
            self.status_label.setText(
                "Formulario oficial: pulsa Completar acceso SOL y luego Iniciar sesión."
                if pending else
                "Inicia sesión en el formulario oficial. No hay credenciales temporales disponibles."
            )
        else:
            self.status_label.setText(
                "Portal cargado. Comprueba el RUC y consulta el buzón en SUNAT."
            )
        self._update_fill()
        self.inbox_button.setEnabled(success and not self._portal.is_login())

    def _portal_navigated(self, _):
        self._update_fill()
        self.inbox_button.setEnabled(False)
        if self._inbox is not None:
            self._inbox.reject()

    def _open_inbox(self):
        if self._portal is None or self._portal.is_login() or self._inbox is not None:
            return
        self._inbox = BuzonInboxDialog(self._portal, self._ruc, self)
        try:
            self._inbox.exec()
        finally:
            dialog, self._inbox = self._inbox, None
            if dialog is not None:
                dialog.deleteLater()

    def _fill_login(self):
        if self._filling or self._portal is None or not self._portal.is_login():
            return
        if self._pending is None:
            # Un segundo clic no cambia el estado ni vuelve a entregar datos.
            return
        if monotonic() >= self._expires_at:
            self._expire_credentials()
            return
        # Un intento por conexión de SIRE. No conservar el secreto aunque el DOM
        # cambie, la conexión falle o el usuario cierre el portal durante el intento.
        ruc, usuario, clave = self._pending
        self._forget_credentials()
        self._filling = True
        self._update_fill()
        portal = self._portal
        self.status_label.setText("Comprobando y completando el formulario oficial...")
        def completed(result):
            if self._portal is not portal:
                return
            self._filling = False
            self._update_fill()
            self.status_label.setText(
                "Datos completados. Verifica el RUC y pulsa Iniciar sesión en SUNAT."
                if result == "completado" else
                "No se pudo reconocer de forma segura el formulario SOL. "
                "Ingresa los datos en el portal oficial o vuelve a conectar la empresa."
            )
        try:
            portal.populate(ruc, usuario, clave, completed)
        except (RuntimeError, ValueError):
            completed(None)

    def _back(self):
        if self._portal is not None:
            self._portal.back()

    def _reload(self):
        if self._portal is not None:
            self._portal.reload()

    def _close_web(self):
        self.close_session()
        self.status_label.setText(
            "Sesión web local eliminada. El token SIRE no cambia. "
            "Si vuelves a abrir el portal, SUNAT puede pedir autenticación."
        )

    def close_session(self):
        self._forget_credentials()
        self._filling = False
        if self._inbox is not None:
            self._inbox.reject()
        portal, self._portal = self._portal, None
        if portal is not None:
            # Ignorar señales tardías de la página anterior.
            portal.blockSignals(True)
            self.portal_layout.removeWidget(portal)
            portal.close_session()
        self.open_button.setEnabled(True)
        for button in (self.fill_button, self.inbox_button, self.back_button,
                       self.reload_button, self.close_button):
            button.setEnabled(False)

    def _open_url(self, url: str):
        # El navegador externo no recibe credenciales, tokens ni cookies del visor.
        if QDesktopServices.openUrl(QUrl(url)):
            self.status_label.setText(
                "Se solicitó abrir el sitio oficial en el navegador externo. Verifica el RUC."
            )
        else:
            self.status_label.setText(
                "No se pudo abrir el navegador. Ingresa manualmente a https://buzon.sunat.gob.pe/."
            )

    def closeEvent(self, event):
        self.close_session()
        super().closeEvent(event)
