"""Tema oscuro común de Syscontable; únicamente presentación de Qt."""
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QTemporaryDir, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPalette, QPen, QPixmap

BG = "#111820"
PANEL = "#19232f"
FIELD = "#202d3a"
BORDER = "#607487"
TEXT = "#f0f5fa"
MUTED = "#b4c2d2"
ACCENT = "#80c4ff"
PRIMARY = "#185c9e"
DISABLED_BG = "#20262e"
DISABLED_TEXT = "#9ba8b6"
SELECTION = "#244b70"
REVIEW_BG = "#59411d"
REVIEW_TEXT = "#ffebc6"
STATUS_COLORS = {
    "LISTO": "#76e0b3",
    "NUEVO": "#76e0b3",
    "REGISTRADO": "#9acbff",
    "YA_REGISTRADO": "#9acbff",
    "REVISAR": "#ffd18b",
}

def sidebar_menu_icon():
    """Icono de tres líneas independiente de las fuentes de Windows."""
    pixmap = QPixmap(40, 40)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(2, 2)
    pen = QPen(QColor("#ffffff"), 1.8)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    for y in (5, 10, 15):
        painter.drawLine(QPointF(3, y), QPointF(17, y))
    painter.end()
    pixmap.setDevicePixelRatio(2.0)
    return QIcon(pixmap)


# Los indicadores se dibujan con Qt, sin fuentes de iconos, dependencias ni
# archivos externos del instalador. El directorio temporal vive con QApplication.
def _indicador(path, state, disabled=False, hover=False):
    pixmap = QPixmap(44, 44)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(2, 2)
    if disabled:
        fill, border, mark = "#29323b", "#586570", "#a1adbb"
    elif state != "unchecked":
        fill, border, mark = "#76bdff", "#c5e5ff", "#102c47"
    else:
        fill, border, mark = "#263b4e" if hover else "#131d27", "#d3edff" if hover else "#a5bbd0", TEXT
    painter.setPen(QPen(QColor(border), 1.7))
    painter.setBrush(QColor(fill))
    painter.drawRoundedRect(QRectF(1.5, 1.5, 19, 19), 3, 3)
    if state != "unchecked":
        pen = QPen(QColor(mark), 2.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        line = QPainterPath()
        if state == "checked":
            line.moveTo(5.5, 11)
            line.lineTo(9.5, 15)
            line.lineTo(16.5, 7.5)
        else:
            line.moveTo(6, 11)
            line.lineTo(16, 11)
        painter.drawPath(line)
    painter.end()
    return pixmap.save(str(path), "PNG")


def _flecha(path, up=False, disabled=False):
    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(2, 2)
    pen = QPen(QColor(DISABLED_TEXT if disabled else TEXT), 2)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    y1, y2 = (10, 6) if up else (6, 10)
    painter.drawLine(QPointF(3.5, y1), QPointF(8, y2))
    painter.drawLine(QPointF(8, y2), QPointF(12.5, y1))
    painter.end()
    return pixmap.save(str(path), "PNG")


def _icon_rules(directory):
    """Devuelve reglas QSS de indicadores; si falla el disco quedan los de Fusion."""
    rules = []
    base = Path(directory)
    for state in ("unchecked", "checked", "indeterminate"):
        for variant in ("normal", "hover", "disabled"):
            file = base / f"{state}-{variant}.png"
            if not _indicador(file, state, variant == "disabled", variant == "hover"):
                return ""
            suffix = f":{state}" + (f":{variant}" if variant != "normal" else "")
            rules.append(
                f'QCheckBox::indicator{suffix}, QAbstractItemView::indicator{suffix} '
                f'{{ image: url("{file.as_posix()}"); }}'
            )
    for direction in ("down", "up"):
        for disabled in (False, True):
            file = base / f"arrow-{direction}-{disabled}.png"
            if not _flecha(file, direction == "up", disabled):
                return ""
            suffix = ":disabled" if disabled else ""
            selectors = [f"QSpinBox::{direction}-arrow{suffix}", f"QDoubleSpinBox::{direction}-arrow{suffix}"]
            if direction == "down":
                selectors += [f"QComboBox::down-arrow{suffix}", f"QDateEdit::down-arrow{suffix}"]
            rules.append(
                ", ".join(selectors) + f' {{ image: url("{file.as_posix()}"); width: 16px; height: 16px; }}'
            )
    return "\n".join(rules)


def _stylesheet():
    return f"""
    QWidget {{ color: {TEXT}; }}
    QDialog, QMainWindow, QStackedWidget {{ background-color: {BG}; }}
    QLabel {{ background-color: transparent; }}
    QLabel#brand {{ font-size: 18px; font-weight: 700; }}
    QLabel#pageTitle, QLabel#title {{ font-size: 20px; font-weight: 700; }}
    QLabel#statusTitle {{ font-size: 13pt; font-weight: 700; }}
    QLabel#subtitle, QLabel#muted {{ color: {MUTED}; }}
    QLabel#connected {{ color: #6ce1b3; font-weight: 700; }}
    QLabel#summary {{ background: {PANEL}; border: 1px solid #42566b;
        border-radius: 8px; padding: 9px; font-weight: 600; }}
    QFrame#sidebar {{ background: #151f2a; border-right: 1px solid #36495b; }}
    QFrame#topbar {{ background: {PRIMARY}; border-bottom: 1px solid #79baff; }}
    QFrame#topbar QLabel#companyName {{ color: #ffffff; font-weight: 700; }}
    QFrame#topbar QLabel#connected {{ color: #b9ffe0; font-weight: 700; }}
    QFrame#panel, QFrame#card {{ background: {PANEL}; border: 1px solid #42566b; border-radius: 10px; }}
    QGroupBox {{ background: {PANEL}; border: 1px solid #42566b; border-radius: 10px;
        margin-top: 14px; padding: 15px 12px 12px; font-weight: 600; }}
    QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 6px; color: {TEXT}; }}
    QGroupBox QLabel {{ font-weight: 400; }}
    QPushButton {{
        background: #26394a; color: {TEXT}; border: 2px solid #536c83;
        border-radius: 8px; padding: 7px 12px; min-height: 22px; font-weight: 600;
    }}
    QPushButton:hover:enabled {{ background: #344d64; border-color: {ACCENT}; }}
    QPushButton:pressed:enabled {{ background: #192b3b; border-color: {ACCENT}; }}
    QPushButton:focus:enabled, QPushButton:default:enabled {{ border-color: #b8e2ff; }}
    QPushButton#primary, QPushButton#primaryButton {{
        background: {PRIMARY}; color: #ffffff; border-color: #79baff; font-weight: 700;
    }}
    QPushButton#primary:hover:enabled, QPushButton#primaryButton:hover:enabled {{
        background: #216bb5; border-color: #c7eaff;
    }}
    QPushButton#primary:pressed:enabled, QPushButton#primaryButton:pressed:enabled {{
        background: #114878; border-color: #c7eaff;
    }}
    QPushButton#primary:focus:enabled, QPushButton#primaryButton:focus:enabled {{ border-color: #e1f3ff; }}
    QFrame#sidebar QPushButton {{ text-align: left; }}
    QPushButton#navActive {{ background: {PRIMARY}; color: #ffffff; border-color: #79baff;
        font-weight: 700; }}
    QPushButton#navActive:hover:enabled {{ background: #216bb5; border-color: #c7eaff; }}
    QPushButton#navActive:pressed:enabled {{ background: #114878; border-color: #c7eaff; }}
    QPushButton#navActive:focus:enabled {{ border-color: #e1f3ff; }}
    QPushButton#sidebarToggle {{
        background: {PRIMARY}; color: #ffffff; border: 1px solid #9acbff;
        border-radius: 6px; padding: 0; min-height: 0;
    }}
    QPushButton#sidebarToggle:hover:enabled {{ background: #216bb5; border-color: #c7eaff; }}
    QPushButton#sidebarToggle:pressed:enabled {{ background: #114878; border-color: #c7eaff; }}
    QPushButton#sidebarToggle:focus:enabled {{ border: 2px solid #e1f3ff; }}
    QPushButton:disabled, QPushButton#primary:disabled, QPushButton#primaryButton:disabled {{
        background: {DISABLED_BG}; color: {DISABLED_TEXT}; border: 2px solid #3d4855;
        font-weight: 400;
    }}
    /* Identificar la pantalla actual aun cuando la navegación esté bloqueada. */
    QPushButton#navActive:disabled {{
        background: {PRIMARY}; color: #c6d9e8; border: 2px solid #597e9f; font-weight: 700;
    }}
    QLineEdit, QComboBox, QAbstractSpinBox, QTextEdit, QPlainTextEdit {{
        background: {FIELD}; color: {TEXT}; border: 2px solid {BORDER};
        border-radius: 7px; padding: 6px 9px; min-height: 22px;
        selection-background-color: {SELECTION}; selection-color: #ffffff;
    }}
    QLineEdit:focus, QComboBox:focus, QAbstractSpinBox:focus, QTextEdit:focus, QPlainTextEdit:focus {{
        border-color: {ACCENT};
    }}
    QLineEdit:read-only {{ background: #19242f; border-color: #43566a; }}
    QLineEdit:disabled, QComboBox:disabled, QAbstractSpinBox:disabled, QTextEdit:disabled, QPlainTextEdit:disabled {{
        background: {DISABLED_BG}; color: {DISABLED_TEXT}; border-color: #3d4855;
    }}
    QComboBox, QDateEdit {{ padding-right: 35px; }}
    QComboBox::drop-down, QDateEdit::drop-down {{
        subcontrol-origin: padding; subcontrol-position: top right; width: 30px;
        background: #2c4154; border-left: 1px solid {BORDER}; border-top-right-radius: 5px;
        border-bottom-right-radius: 5px;
    }}
    QComboBox::drop-down:hover:enabled, QDateEdit::drop-down:hover:enabled {{ background: #42627c; }}
    QComboBox::drop-down:disabled, QDateEdit::drop-down:disabled {{
        background: {DISABLED_BG}; border-color: #3d4855;
    }}
    QComboBox QAbstractItemView {{
        background: {PANEL}; color: {TEXT}; padding: 4px;
        selection-background-color: {SELECTION}; selection-color: #ffffff; border: 1px solid {BORDER};
    }}
    QComboBox QAbstractItemView::item {{ min-height: 24px; padding: 3px 6px; }}
    QCheckBox {{ color: {TEXT}; spacing: 9px; min-height: 26px; background: transparent;
        border: 1px solid transparent; border-radius: 4px; padding: 2px; }}
    QCheckBox:hover:enabled {{ background: #1d2d3d; }}
    QCheckBox:focus:enabled {{ border-color: {ACCENT}; }}
    QCheckBox:disabled {{ color: {DISABLED_TEXT}; }}
    QCheckBox::indicator, QAbstractItemView::indicator {{ width: 22px; height: 22px; }}
    QTableView, QTreeView, QListView {{
        background: {PANEL}; alternate-background-color: #202f3d; color: {TEXT};
        gridline-color: #3b4c5e; border: 1px solid #53677b; border-radius: 6px;
        selection-background-color: {SELECTION}; selection-color: #ffffff;
    }}
    QTableView:focus, QTreeView:focus, QListView:focus {{ border-color: {ACCENT}; }}
    QTableView::item:hover:!selected {{ background: #2c4053; }}
    QHeaderView::section {{
        background: #26384a; color: {TEXT}; padding: 8px 6px;
        border: none; border-right: 1px solid #465a6e; border-bottom: 1px solid {BORDER};
        font-weight: 700;
    }}
    QScrollBar:vertical {{ background: #151e28; width: 14px; margin: 0; }}
    QScrollBar:horizontal {{ background: #151e28; height: 14px; margin: 0; }}
    QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{
        background: #667d93; border: 2px solid #202c38; border-radius: 6px;
        min-height: 30px; min-width: 30px;
    }}
    QScrollBar::handle:hover {{ background: #93b0ca; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
    QTabWidget::pane {{ border: 1px solid #36495b; background: {BG}; }}
    QTabBar::tab {{ background: {PANEL}; color: {MUTED}; padding: 10px 18px;
        border: 1px solid #465a6e; }}
    QTabBar::tab:selected {{ background: #254b70; border-bottom: 3px solid {ACCENT}; color: #ffffff; }}
    QTabBar::tab:hover:enabled {{ background: #30465b; color: #ffffff; }}
    QTabBar::tab:disabled {{ background: {DISABLED_BG}; color: {DISABLED_TEXT}; }}
    QProgressBar {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 6px;
        color: {TEXT}; text-align: center; min-height: 20px; }}
    QProgressBar::chunk {{ background: {PRIMARY}; border-radius: 5px; }}
    QToolTip {{ color: {TEXT}; background: #26384a; border: 1px solid {ACCENT}; padding: 4px; }}
    """


def apply_theme(app):
    """Aplicar antes de crear ventanas (incluidos los diálogos modales)."""
    app.setStyle("Fusion")
    palette = QPalette()
    roles = QPalette.ColorRole
    for role, color in (
        (roles.Window, BG), (roles.WindowText, TEXT), (roles.Base, FIELD),
        (roles.AlternateBase, PANEL), (roles.Text, TEXT), (roles.Button, FIELD),
        (roles.ButtonText, TEXT), (roles.Highlight, SELECTION),
        (roles.HighlightedText, "#ffffff"), (roles.PlaceholderText, MUTED),
        (roles.ToolTipBase, PANEL), (roles.ToolTipText, TEXT),
        (roles.Light, "#6c859c"), (roles.Mid, BORDER), (roles.Dark, "#0c1219"),
    ):
        palette.setColor(role, QColor(color))
    for role in (roles.WindowText, roles.Text, roles.ButtonText, roles.PlaceholderText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(DISABLED_TEXT))
    app.setPalette(palette)
    font = QFont(app.font())
    font.setPointSize(10)
    app.setFont(font)
    # Conservamos la propiedad en QApplication hasta que la aplicación cierre.
    # No se escriben datos de empresa ni credenciales.
    directory = getattr(app, "_syscontable_theme_icons", None)
    if directory is None:
        directory = QTemporaryDir()
        app._syscontable_theme_icons = directory
    icons = _icon_rules(directory.path()) if directory.isValid() else ""
    app.setStyleSheet(_stylesheet() + icons)
