from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QLabel,
    QMessageBox,
    QPushButton,
    QProgressBar,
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
    progress = Signal(str, int, int)

    def __init__(self, operation, update=None, parent=None):
        super().__init__(parent)
        self.operation = operation
        self.update = update
        self.result = None
        self.error = None

    def run(self):
        try:
            self.result = (
                check_for_update()
                if self.operation == "check"
                else download_verified_installer(self.update, self.progress.emit)
            )
        except Exception as error:
            self.error = str(error)


class UpdateView(QWidget):
    """Pantalla para buscar e instalar versiones estables de GitHub Releases."""

    busy_changed = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._latest_update = None
        self._worker = None
        self.is_busy = False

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

        self.progress_bar = QProgressBar()
        self.progress_bar.setMinimumHeight(24)
        self.progress_bar.setAccessibleName("Progreso de actualización")
        self.progress_bar.hide()
        panel_layout.addWidget(self.progress_bar)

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
        self.is_busy = busy
        self.busy_changed.emit(busy)
        self.check_button.setEnabled(not busy)
        self.install_button.setEnabled(
            not busy and self._latest_update is not None
        )
        self.status.setText(message)
        if not busy:
            self.progress_bar.hide()

    def _check(self):
        if self.is_busy:
            return
        self._latest_update = None
        self._set_busy(True, "Consultando las versiones oficiales publicadas...")
        self._worker = _UpdateWorker("check", parent=self)
        self._worker.finished.connect(self._worker_finished)
        self._worker.start()

    def _on_check_completed(self, result, error):
        self._set_busy(False, error or result["message"])
        if error:
            self._latest_update = None
            self.install_button.setEnabled(False)
            self.status.setText(error)
            QMessageBox.warning(self, "Actualización", error)
            return

        self._latest_update = result if result.get("available") else None
        self.status.setText(result["message"])
        if result.get("release_url"):
            self.status.setText(result["message"] + "\n" + result["release_url"])
        self.install_button.setEnabled(self._latest_update is not None)

    def _install(self):
        if self.is_busy or not self._latest_update:
            return
        version = self._latest_update["latest_version"]
        answer = QMessageBox.question(
            self,
            "Instalar actualización",
            f"Se descargará Syscontable {version}. La aplicación se cerrará "
            "para instalar la actualización y volverá a abrirse en Conexión SUNAT. ¿Deseas continuar?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        self._set_busy(True, "Descargando instalador y verificando su integridad...")
        self.progress_bar.setRange(0, 0)
        self.progress_bar.show()
        self._worker = _UpdateWorker("download", self._latest_update, self)
        self._worker.progress.connect(self._on_progress)
        self._worker.finished.connect(self._worker_finished)
        self._worker.start()

    def _worker_finished(self):
        worker = self._worker
        self._worker = None
        if worker is None:
            return
        operation, result, error = worker.operation, worker.result, worker.error
        worker.deleteLater()
        if operation == "check":
            self._on_check_completed(result, error)
        else:
            self._on_download_completed(result, error)

    def _on_progress(self, stage, downloaded, total):
        if not self.is_busy:
            return
        if stage == "download":
            if total > 0:
                self.progress_bar.setRange(0, 100)
                self.progress_bar.setValue(min(100, downloaded * 100 // total))
                self.status.setText(f"Descargando actualización: {downloaded / 1048576:.1f} de {total / 1048576:.1f} MB")
            else:
                self.progress_bar.setRange(0, 0)
                self.status.setText(f"Descargando actualización: {downloaded / 1048576:.1f} MB")
        elif stage == "ready":
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(100)
            self.status.setText("Descarga verificada. Preparando la instalación...")
        else:
            self.progress_bar.setRange(0, 0)
            self.status.setText("Verificando la integridad del instalador (SHA-256)..." if stage == "verify"
                                else "Obteniendo la suma de verificación SHA-256...")

    def _on_download_completed(self, installer, error):
        if error:
            self._set_busy(False, error)
            QMessageBox.critical(self, "No se pudo actualizar", error)
            return
        try:
            launch_installer(installer)
            self.is_busy = False  # Allow the window to close after verified download.
            QApplication.quit()
        except UpdateError as launch_error:
            self._set_busy(False, str(launch_error))
            QMessageBox.critical(self, "No se pudo actualizar", str(launch_error))
