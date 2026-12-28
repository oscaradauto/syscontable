from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from desktop.app.services.update_service import (
    UpdateError,
    check_for_update,
    download_verified_installer,
    launch_installer,
)
from desktop.app.version import VERSION


class _UpdateWorker(QThread):
    completed = Signal(object, object)

    def __init__(self, operation, update=None, parent=None):
        super().__init__(parent)
        self.operation = operation
        self.update = update

    def run(self):
        try:
            result = (
                check_for_update()
                if self.operation == "check"
                else download_verified_installer(self.update)
            )
            self.completed.emit(result, None)
        except Exception as error:
            self.completed.emit(None, str(error))


class UpdateView(QWidget):
    """Pantalla para buscar e instalar versiones estables de GitHub Releases."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._latest_update = None
        self._worker = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 26, 28, 24)
        layout.setSpacing(16)

        title = QLabel("Actualizar sistema")
        title.setObjectName("pageTitle")
        layout.addWidget(title)

        subtitle = QLabel(
            "Syscontable solo consulta versiones estables publicadas en GitHub Releases. "
            "Los cambios que permanezcan en ramas de desarrollo no aparecerán aquí."
        )
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        panel = QFrame()
        panel.setObjectName("panel")
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(20, 18, 20, 18)
        panel_layout.setSpacing(12)

        heading = QLabel("Versiones oficiales")
        heading.setStyleSheet("font-size: 12pt; font-weight: 750;")
        panel_layout.addWidget(heading)

        self.status = QLabel(
            f"Versión instalada: {VERSION}. Busca actualizaciones para consultar GitHub."
        )
        self.status.setObjectName("muted")
        self.status.setWordWrap(True)
        panel_layout.addWidget(self.status)

        self.check_button = QPushButton("Buscar actualizaciones")
        self.check_button.setObjectName("primary")
        self.check_button.clicked.connect(self._check)
        panel_layout.addWidget(self.check_button)

        self.install_button = QPushButton("Descargar e instalar actualización")
        self.install_button.setObjectName("primary")
        self.install_button.setEnabled(False)
        self.install_button.clicked.connect(self._install)
        panel_layout.addWidget(self.install_button)

        layout.addWidget(panel)
        layout.addStretch()

    def _set_busy(self, busy, message):
        self.check_button.setEnabled(not busy)
        self.install_button.setEnabled(
            not busy and self._latest_update is not None
        )
        self.status.setText(message)

    def _check(self):
        self._latest_update = None
        self._set_busy(True, "Consultando las versiones oficiales publicadas...")
        self._worker = _UpdateWorker("check", parent=self)
        self._worker.completed.connect(self._on_check_completed)
        self._worker.start()

    def _on_check_completed(self, result, error):
        self.check_button.setEnabled(True)
        if error:
            self._latest_update = None
            self.install_button.setEnabled(False)
            self.status.setText(error)
            QMessageBox.warning(self, "Actualización", error)
            return

        self._latest_update = result if result.get("available") else None
        self.status.setText(result["message"])
        if result.get("release_url"):
            self.status.setText(result["message"] + "\\n" + result["release_url"])
        self.install_button.setEnabled(self._latest_update is not None)

    def _install(self):
        if not self._latest_update:
            return
        version = self._latest_update["latest_version"]
        answer = QMessageBox.question(
            self,
            "Instalar actualización",
            f"Se descargará Syscontable {version}. La aplicación se cerrará "
            "para instalar la actualización. ¿Deseas continuar?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        self._set_busy(True, "Descargando instalador y verificando su integridad...")
        self._worker = _UpdateWorker("download", self._latest_update, self)
        self._worker.completed.connect(self._on_download_completed)
        self._worker.start()

    def _on_download_completed(self, installer, error):
        if error:
            self._set_busy(False, error)
            QMessageBox.critical(self, "No se pudo actualizar", error)
            return
        try:
            launch_installer(installer)
            QApplication.quit()
        except UpdateError as launch_error:
            self._set_busy(False, str(launch_error))
            QMessageBox.critical(self, "No se pudo actualizar", str(launch_error))
