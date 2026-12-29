import sys
import subprocess
import time
from pathlib import Path

import requests

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QMessageBox, QTabWidget, QVBoxLayout, QWidget

from desktop.app.views.empresas_view import EmpresasView
from desktop.app.views.sunat_config_view import SunatConfigView
from desktop.app.version import VERSION


class SyscontableWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Syscontable v{VERSION}")
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            available = screen.availableGeometry()
            width = max(640, min(900, int(available.width() * 0.85)))
            height = max(480, min(800, available.height() - 48))
            self.resize(width, height)
            self.setMinimumSize(min(640, width), min(480, height))
        else:
            self.resize(900, 740)

        self.setStyleSheet(
            """
            QTabWidget::pane {
                border: 1px solid #2a323c;
                background: #0f1216;
            }
            QTabBar::tab {
                background: #151a20;
                color: #8f9baa;
                padding: 11px 20px;
                border: 1px solid #2a323c;
                border-bottom: none;
            }
            QTabBar::tab:selected {
                color: #f0f2f5;
                background: #202a35;
                border-bottom: 2px solid #4da6ff;
            }
            """
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        tabs = QTabWidget()
        tabs.setTabPosition(QTabWidget.TabPosition.North)
        sunat_view = SunatConfigView()
        empresas_view = EmpresasView()
        tabs.addTab(sunat_view, "Conexion SUNAT")
        tabs.addTab(empresas_view, "Configuracion")
        def session_changed(connected):
            tabs.setTabEnabled(1, not connected)
            tabs.tabBar().setVisible(not connected)

        sunat_view.session_changed.connect(session_changed)

        def refresh_view(index):
            if tabs.widget(index) is sunat_view:
                sunat_view.refresh_companies()
            elif tabs.widget(index) is empresas_view:
                empresas_view._load_companies()

        tabs.currentChanged.connect(refresh_view)
        layout.addWidget(tabs)



def _start_packaged_backend():
    """Inicia la API incluida en el instalador; en desarrollo se inicia por separado."""
    if not getattr(sys, "frozen", False):
        return None

    backend_exe = Path(sys._MEIPASS) / "backend" / "SyscontableBackend.exe"
    if not backend_exe.is_file():
        QMessageBox.critical(
            None, "Syscontable", "No se encontró el ejecutable local de la API."
        )
        return None

    health_url = "http://127.0.0.1:8000/api/v1/health"
    try:
        requests.get(health_url, timeout=1).raise_for_status()
        return None
    except requests.RequestException:
        pass

    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        process = subprocess.Popen(
            [str(backend_exe)],
            cwd=str(Path(sys.executable).resolve().parent),
            creationflags=creation_flags,
        )
    except OSError as error:
        QMessageBox.critical(None, "Syscontable", f"No se pudo iniciar la API: {error}")
        return None

    for _ in range(25):
        if process.poll() is not None:
            QMessageBox.warning(
                None,
                "API de Syscontable",
                "La API local se cerró al iniciar. Verifica el archivo .env y MySQL.",
            )
            return None
        try:
            requests.get(health_url, timeout=1).raise_for_status()
            return process
        except requests.RequestException:
            time.sleep(0.4)

    QMessageBox.warning(
        None,
        "API de Syscontable",
        "La API no respondió. Verifica la configuración local y MySQL.",
    )
    return process


def _stop_packaged_backend(process):
    if process is not None and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()


def main():
    app = QApplication(sys.argv)
    backend_process = _start_packaged_backend()
    app.aboutToQuit.connect(lambda: _stop_packaged_backend(backend_process))
    window = SyscontableWindow()
    window.showMaximized()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
