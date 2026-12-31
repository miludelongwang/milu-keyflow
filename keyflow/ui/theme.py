"""Design tokens and the single QSS stylesheet for KeyFlow."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication, QPushButton, QWidget

C = {
    "bg": "#F4F5F2",
    "surface": "#FFFFFF",
    "surface_soft": "#FAFBF9",
    "surface_alt": "#F1F4F1",
    "border": "#DDE3DE",
    "border_soft": "#E7ECE8",
    "border_strong": "#C9D3CD",
    "text": "#18201C",
    "muted": "#5F6D64",
    "faint": "#8A958E",
    "disabled": "#A7B1AB",
    "primary": "#0F6B5C",
    "primary_hover": "#0B564A",
    "primary_soft": "#E5F2EF",
    "primary_line": "#BFDCD4",
    "success": "#1D7A4F",
    "success_soft": "#E7F3EC",
    "warning": "#A8650A",
    "warning_soft": "#FBF1E2",
    "danger": "#BF3B32",
    "danger_soft": "#FBEAE8",
    "danger_line": "#F0CFCB",
}

FONT_UI = '"Segoe UI Variable Text", "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif'
FONT_MONO = '"Cascadia Mono", "Consolas", monospace'

_ASSETS = Path(__file__).resolve().parent.parent / "assets"


def qss() -> str:
    check = (_ASSETS / "check-white.svg").as_posix()
    down = (_ASSETS / "chevron-down.svg").as_posix()
    return f"""
QWidget {{
    color: {C['text']};
    font-family: {FONT_UI};
    font-size: 14px;
}}
QMainWindow, QDialog {{ background: {C['bg']}; }}
QToolTip {{
    background: #24312B; color: #FFFFFF; border: none; padding: 5px 8px; border-radius: 6px;
}}
#TopBar {{ background: {C['surface']}; border-bottom: 1px solid {C['border']}; }}
#Sidebar {{ background: {C['surface_soft']}; border-right: 1px solid {C['border']}; }}
#Inspector {{ background: {C['surface']}; border-left: 1px solid {C['border']}; }}
#Editor {{ background: {C['bg']}; }}
#LogDrawer {{ background: {C['surface']}; border-top: 1px solid {C['border']}; }}
#LogPreview {{ background: {C['surface_soft']}; border-left: 1px solid {C['border']}; }}
#EmptyLogo {{ background: {C['primary_soft']}; border-radius: 16px; }}

QLineEdit#ProjectNameEdit {{
    background: transparent; border: 1px solid transparent; border-radius: 6px;
    padding: 3px 5px; font-size: 20px; font-weight: 600; color: {C['text']};
}}
QLineEdit#ProjectNameEdit:hover {{ border-color: {C['border']}; background: {C['surface']}; }}
QLineEdit#ProjectNameEdit:focus {{ border-color: {C['primary']}; background: {C['surface']}; }}
QLineEdit#ProjectNameEdit:disabled {{ color: {C['text']}; background: transparent; border-color: transparent; }}

QLabel[role="h1"] {{ font-size: 20px; font-weight: 600; }}
QLabel[role="title"] {{ font-size: 16px; font-weight: 600; }}
QLabel[role="brand"] {{ font-size: 17px; font-weight: 600; color: {C['text']}; }}
QLabel[role="section"] {{ font-size: 12px; font-weight: 600; color: {C['muted']}; }}
QLabel[role="muted"] {{ color: {C['muted']}; }}
QLabel[role="small"] {{ font-size: 12px; color: {C['muted']}; }}
QLabel[role="tiny"] {{ font-size: 11px; color: {C['faint']}; }}
QLabel[role="mono"] {{ font-family: {FONT_MONO}; }}
QLabel[role="error"] {{ color: {C['danger']}; font-size: 12px; }}
QLabel[role="stepTitle"] {{ font-size: 14px; font-weight: 600; }}
QLabel[role="stepDetail"] {{ color: {C['muted']}; font-size: 12px; }}
QLabel[role="stepDetail"][disabled="true"] {{ color: {C['disabled']}; }}
QLabel[role="stepTitle"][disabled="true"] {{ color: {C['disabled']}; }}
QLabel[role="badgeError"] {{
    color: {C['danger']}; background: {C['danger_soft']}; border-radius: 6px;
    padding: 2px 7px; font-size: 11px;
}}
QLabel[role="pill"] {{
    color: {C['muted']}; background: {C['surface_alt']}; border-radius: 10px;
    padding: 3px 9px; font-size: 12px;
}}
QLabel[role="pillRun"] {{
    color: {C['success']}; background: {C['success_soft']}; border-radius: 10px;
    padding: 3px 9px; font-size: 12px; font-weight: 600;
}}
QLabel[role="pillPaused"] {{
    color: {C['warning']}; background: {C['warning_soft']}; border-radius: 10px;
    padding: 3px 9px; font-size: 12px; font-weight: 600;
}}
QLabel[role="pillRecord"] {{
    color: {C['danger']}; background: {C['danger_soft']}; border-radius: 10px;
    padding: 3px 9px; font-size: 12px; font-weight: 600;
}}
QFrame[role="card"] {{
    background: {C['surface']}; border: 1px solid {C['border']}; border-radius: 12px;
}}
QFrame[role="softCard"] {{
    background: {C['surface_soft']}; border: 1px solid {C['border_soft']}; border-radius: 10px;
}}

/* project list */
QFrame#ProjectItem {{
    background: transparent; border: 1px solid transparent; border-radius: 10px;
}}
QFrame#ProjectItem:hover {{ background: #F0F4F1; }}
QFrame#ProjectItem[selected="true"] {{
    background: {C['primary_soft']}; border: 1px solid {C['primary_line']};
}}
QFrame#ProjectItem[drop="true"] {{ border: 1px dashed {C['primary']}; }}
QLabel#ProjectName {{ font-weight: 500; }}
QLabel#ProjectMeta {{ color: {C['muted']}; font-size: 12px; }}
QFrame#ProjectItem[selected="true"] QLabel#ProjectMeta {{ color: {C['primary_hover']}; }}
QLabel#StatusDot {{ border-radius: 3px; min-width: 6px; max-width: 6px; min-height: 6px; max-height: 6px; }}

/* buttons */
QPushButton {{
    background: {C['surface']}; color: {C['text']}; border: 1px solid {C['border_strong']};
    border-radius: 8px; padding: 7px 12px; outline: none;
}}
QPushButton:hover {{ background: {C['surface_alt']}; }}
QPushButton:pressed {{ background: #E7ECE8; }}
QPushButton:focus {{ border: 1px solid {C['primary']}; }}
QPushButton:disabled {{
    color: {C['disabled']}; background: #F4F6F4; border-color: {C['border_soft']};
}}
QPushButton[variant="primary"] {{
    background: {C['primary']}; color: #FFFFFF; border: 1px solid {C['primary']};
    font-weight: 600; padding: 8px 16px;
}}
QPushButton[variant="primary"]:hover {{ background: {C['primary_hover']}; border-color: {C['primary_hover']}; }}
QPushButton[variant="primary"]:pressed {{ background: #083F37; }}
QPushButton[variant="primary"]:disabled {{
    background: #A9C5BF; color: #F2FAF8; border-color: #A9C5BF;
}}
QPushButton[variant="soft"] {{
    background: {C['primary_soft']}; color: {C['primary_hover']}; border: 1px solid {C['primary_line']};
    font-weight: 500;
}}
QPushButton[variant="soft"]:hover {{ background: #D9ECE6; }}
QPushButton[variant="soft"]:disabled {{ background: #F1F5F3; color: #A7B1AB; border-color: #E5E9E6; }}
QPushButton[variant="danger"] {{
    background: {C['surface']}; color: {C['danger']}; border: 1px solid #E6C4C0;
    font-weight: 500;
}}
QPushButton[variant="danger"]:hover {{ background: {C['danger_soft']}; }}
QPushButton[variant="danger"]:disabled {{
    color: #D7B8B5; background: #F7F8F7; border-color: {C['border_soft']};
}}
QPushButton[variant="ghost"] {{
    background: transparent; border: 1px solid transparent; color: {C['muted']};
    padding: 6px 9px;
}}
QPushButton[variant="ghost"]:hover {{ background: {C['surface_alt']}; color: {C['text']}; }}
QPushButton[variant="ghost"]:focus {{ border: 1px solid {C['primary']}; }}
QPushButton[variant="link"] {{
    background: transparent; border: none; color: {C['primary']}; padding: 3px 5px;
    font-weight: 500;
}}
QPushButton[variant="link"]:hover {{ color: {C['primary_hover']}; text-decoration: underline; }}
QPushButton[variant="link"]:disabled {{ color: {C['disabled']}; text-decoration: none; }}
QPushButton[variant="icon"] {{
    background: transparent; border: 1px solid transparent; padding: 5px; border-radius: 7px;
}}
QPushButton[variant="icon"]:hover {{ background: {C['surface_alt']}; }}
QPushButton[variant="icon"]:focus {{ border: 1px solid {C['primary']}; }}
QPushButton[variant="segment"] {{
    background: transparent; border: none; padding: 6px 14px; border-radius: 7px;
    color: {C['muted']};
}}
QPushButton[variant="segment"]:checked {{
    background: {C['surface']}; color: {C['primary_hover']}; font-weight: 600;
    border: 1px solid {C['border']};
}}
QPushButton#SidebarNew {{
    background: {C['primary']}; color: #FFFFFF; border: 1px solid {C['primary']};
    border-radius: 8px; padding: 8px 10px; font-weight: 600;
}}
QPushButton#SidebarNew:hover {{ background: {C['primary_hover']}; }}

/* inputs */
QLineEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox, QKeySequenceEdit {{
    background: {C['surface']}; color: {C['text']}; border: 1px solid #CFD8D2;
    border-radius: 8px; padding: 6px 9px; selection-background-color: {C['primary']};
    selection-color: #FFFFFF;
}}
QLineEdit:hover, QPlainTextEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover,
QKeySequenceEdit:hover {{ border-color: #AEBDB4; }}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus,
QDoubleSpinBox:focus, QKeySequenceEdit:focus {{ border: 1px solid {C['primary']}; }}
QLineEdit:disabled, QPlainTextEdit:disabled, QComboBox:disabled, QSpinBox:disabled,
QDoubleSpinBox:disabled, QKeySequenceEdit:disabled {{
    background: #F5F7F5; color: {C['faint']}; border-color: {C['border_soft']};
}}
QComboBox {{ min-height: 22px; padding-right: 26px; }}
QComboBox::drop-down {{ border: none; width: 24px; subcontrol-origin: padding; subcontrol-position: center right; }}
QComboBox::down-arrow {{ image: url("{down}"); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{
    background: {C['surface']}; border: 1px solid {C['border']}; outline: 0;
    selection-background-color: {C['primary_soft']}; selection-color: {C['primary_hover']};
    padding: 4px; border-radius: 8px;
}}
QAbstractSpinBox {{ padding-right: 8px; }}
QKeySequenceEdit QLineEdit {{ border: none; padding: 0px; background: transparent; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{
    width: 16px; height: 16px; border: 1px solid #B8C4BC; border-radius: 4px; background: #FFFFFF;
}}
QCheckBox::indicator:hover {{ border-color: {C['primary']}; }}
QCheckBox::indicator:checked {{
    background: {C['primary']}; border-color: {C['primary']};
    image: url("{check}");
}}
QCheckBox::indicator:disabled {{ background: #EEF1EE; border-color: {C['border']}; }}
QTextEdit, QTextBrowser {{ background: transparent; border: none; }}

/* step cards */
QFrame#StepCard {{
    background: {C['surface']}; border: 1px solid #E1E7E2; border-radius: 12px;
}}
QFrame#StepCard:hover {{ border-color: #C6D4CB; }}
QFrame#StepCard[selected="true"] {{
    background: #F7FBFA; border: 1.5px solid {C['primary']};
}}
QFrame#StepCard[disabled="true"] {{ background: #FAFBFA; border-color: #E8ECE9; }}
QFrame#StepCard[drop="true"] {{ border: 2px dashed {C['primary']}; }}
QWidget#ChildrenArea {{
    background: {C['surface_soft']}; border-left: 2px solid {C['border']}; border-radius: 7px;
}}
QFrame#IconTile {{ background: {C['surface_alt']}; border-radius: 8px; }}
QFrame#PreviewBox {{ background: {C['surface_alt']}; border-radius: 6px; border: 1px solid {C['border_soft']}; }}

/* banners and misc */
QFrame#ErrorBanner {{
    background: {C['danger_soft']}; border: 1px solid {C['danger_line']}; border-radius: 8px;
}}
QFrame#ErrorBanner QLabel {{ color: {C['danger']}; font-size: 12px; }}
QFrame#HintBanner {{
    background: {C['primary_soft']}; border: 1px solid {C['primary_line']}; border-radius: 8px;
}}
QFrame#HintBanner QLabel {{ color: {C['primary_hover']}; font-size: 12px; }}
QFrame#Divider {{ background: {C['border_soft']}; max-height: 1px; min-height: 1px; border: none; }}
QFrame#VDivider {{ background: {C['border']}; max-width: 1px; min-width: 1px; border: none; }}
QScrollArea {{ border: none; background: transparent; }}
QWidget#ScrollContent {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #D0D9D3; min-height: 32px; border-radius: 4px; }}
QScrollBar::handle:vertical:hover {{ background: #B5C2B9; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #D0D9D3; min-width: 32px; border-radius: 4px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0px; }}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}
QListWidget {{ background: {C['surface']}; border: none; outline: 0; }}
QListWidget::item {{ padding: 6px 8px; border-radius: 6px; }}
QListWidget::item:selected {{ background: {C['primary_soft']}; color: {C['primary_hover']}; }}
QListWidget::item:hover {{ background: {C['surface_alt']}; }}
QMenu {{
    background: {C['surface']}; border: 1px solid {C['border']}; border-radius: 8px; padding: 4px;
}}
QMenu::item {{ padding: 7px 26px 7px 12px; border-radius: 6px; color: {C['text']}; }}
QMenu::item:selected {{ background: {C['primary_soft']}; color: {C['primary_hover']}; }}
QMenu::item:disabled {{ color: {C['disabled']}; }}
QMenu::separator {{ height: 1px; background: {C['border_soft']}; margin: 4px 8px; }}
QDialog#AddStepDialog {{ background: {C['bg']}; }}
QFrame#AddTypeButton {{
    background: {C['surface']}; border: 1px solid {C['border']}; border-radius: 10px;
}}
QFrame#AddTypeButton:hover {{ border: 1px solid {C['primary']}; background: #F7FBFA; }}
QFrame#AddTypeButton[pressed="true"] {{ background: {C['primary_soft']}; }}
QFrame#ImageThumb {{ background: {C['surface_alt']}; border: 1px solid {C['border']}; border-radius: 7px; }}
QFrame#ImageThumb:hover {{ border-color: {C['primary']}; }}
QLabel#SectionTitle {{ font-size: 12px; font-weight: 600; color: {C['muted']}; }}
QLabel#Toast {{
    background: #24312B; color: #FFFFFF; border-radius: 9px; padding: 9px 16px; font-size: 13px;
}}
"""


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    palette = app.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor(C["bg"]))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(C["text"]))
    palette.setColor(QPalette.ColorRole.Base, QColor(C["surface"]))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(C["surface_soft"]))
    palette.setColor(QPalette.ColorRole.Text, QColor(C["text"]))
    palette.setColor(QPalette.ColorRole.Button, QColor(C["surface"]))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(C["text"]))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(C["primary"]))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(C["faint"]))
    app.setPalette(palette)
    font = QFont("Microsoft YaHei UI")
    font.setPixelSize(14)
    app.setFont(font)
    app.setStyleSheet(qss())


def repolish(widget: QWidget) -> None:
    style = widget.style()
    if style is not None:
        style.unpolish(widget)
        style.polish(widget)
    widget.update()


def make_button(text: str, variant: str = "", icon_name: str | None = None,
                icon_color: str | None = None, parent=None):
    from . import icons
    btn = QPushButton(text, parent)
    if variant:
        btn.setProperty("variant", variant)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    if icon_name:
        if variant == "primary":
            color = "#FFFFFF"
        elif variant == "danger":
            color = C["danger"]
        elif variant in ("soft", "link"):
            color = C["primary_hover"] if variant == "soft" else C["primary"]
        else:
            color = icon_color or C["muted"]
        btn.setIcon(icons.icon(icon_name, color, 16))
        btn.setIconSize(QSize(16, 16))
    return btn
