import sys

from PySide6.QtWidgets import QApplication

from desktop.app.views.sunat_config_view import SunatConfigView


def main():
    app = QApplication(sys.argv)
    window = SunatConfigView()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
