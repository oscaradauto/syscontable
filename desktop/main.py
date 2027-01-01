import sys
from pathlib import Path

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QMessageBox, QTabWidget, QVBoxLayout, QWidget

from desktop.app.views.empresas_view import EmpresasView
from desktop.app.views.sunat_config_view import SunatConfigView
from desktop.app.version import VERSION
from desktop.app.ui.theme import apply_theme
from desktop.app.services.backend_lifecycle import (
    start_packaged_backend as _start_packaged_backend,
    stop_packaged_backend as _stop_packaged_backend,
)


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

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        tabs = QTabWidget()
        tabs.setTabPosition(QTabWidget.TabPosition.North)
        sunat_view = SunatConfigView()
        self.sunat_view = sunat_view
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

    def closeEvent(self, event):
        workspace = getattr(self.sunat_view, "workspace", None)
        if workspace is not None and workspace.buzon_en_curso:
            event.ignore()
            workspace.cancelar_prueba_buzon()
            QMessageBox.information(self, "Buzón SUNAT",
                                    "Espera a que termine la cancelación y vuelve a cerrar.")
            return
        if workspace is not None and workspace.update_view.is_busy:
            event.ignore()
            QMessageBox.information(self, "Actualizar sistema",
                                    "Espera a que termine la descarga antes de cerrar.")
            return
        self.sunat_view.invalidar_preparacion_buzon()
        super().closeEvent(event)


def main():
    if sys.argv[1:] == ["--package-check"]:
        # Build-time verification only: no DB, SUNAT, or API startup.
        import io
        import openpyxl
        import psutil
        import requests
        from packaging.version import Version

        if not getattr(sys, "frozen", False):
            return 1
        app = QApplication(sys.argv[:1])
        apply_theme(app)
        widget = QWidget()
        widget.close()
        workbook = openpyxl.Workbook()
        workbook.active["A1"] = "Syscontable"
        stream = io.BytesIO()
        workbook.save(stream)
        stream.seek(0)
        if openpyxl.load_workbook(stream).active["A1"].value != "Syscontable":
            return 1
        if not psutil.Process().pid or not requests.__version__ or not Version(VERSION):
            return 1
        backend = Path(sys._MEIPASS) / "backend" / "SyscontableBackend.exe"
        return 0 if backend.is_file() else 1

    after_update = "--after-update" in sys.argv[1:]
    app = QApplication([arg for arg in sys.argv if arg != "--after-update"])
    apply_theme(app)
    try:
        backend_process = _start_packaged_backend(after_update=after_update)
    except RuntimeError as error:
        QMessageBox.critical(None, "API de Syscontable", str(error))
        return 1
    app.aboutToQuit.connect(lambda: _stop_packaged_backend(backend_process))
    window = SyscontableWindow()
    def cerrar_buzon():
        workspace = getattr(window.sunat_view, "workspace", None)
        if workspace is not None:
            workspace.esperar_fin_buzon()
        window.sunat_view.invalidar_preparacion_buzon()

    app.aboutToQuit.connect(cerrar_buzon)
    window.showMaximized()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
