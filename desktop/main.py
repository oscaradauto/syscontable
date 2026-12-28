import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QTabWidget, QVBoxLayout, QWidget

from desktop.app.views.empresas_view import EmpresasView
from desktop.app.views.sunat_config_view import SunatConfigView


class SyscontableWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Syscontable v1.0")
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
        tabs.currentChanged.connect(
            lambda index: sunat_view.refresh_companies() if index == 0 else None
        )
        layout.addWidget(tabs)


def main():
    app = QApplication(sys.argv)
    window = SyscontableWindow()
    window.showMaximized()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
