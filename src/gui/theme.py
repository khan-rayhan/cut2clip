"""Claymorphism theme for the Cut2Clip GUI (final, 2026-12-13).

Puffy translucent pastel panels (peach / baby blue / mint /
lilac) with thick white highlight borders and 26px rounded
corners over a warm cream page with soft ambient pastel glows
(painted by the main window; no backdrop blur — PySide6 QSS
cannot do it, so the glow shows through the translucent fills),
deep-plum text, and a darkened pink primary (#C22E63,
5.43:1 on white — the preview pink #E85D8A is only 3.3:1).
Fonts are Fredoka/Nunito with Segoe UI fallback; no fonts are
bundled. Plain PySide6 QSS only. The main window paints the
cream page and soft clay shadows behind panels; panel fills
come from this sheet via the ``variant`` dynamic property.
"""

import sys
from pathlib import Path

from PySide6.QtGui import QFontDatabase, QPixmap

STYLE = """
QMainWindow, QWidget {
    background: transparent;
    color: #4A2C6D;
    font-family: {body_font};
    font-size: 13px;
}
QMainWindow { background: #FFF3E8; }
QLabel { color: #4A2C6D; background: transparent; }
QLabel#muted { color: #6B5585; }
QLabel#section {
    font-family: {heading_font};
    font-size: 16px;
    font-weight: bold;
    color: #4A2C6D;
}
QLabel#option { font-weight: 600; color: #4A2C6D; }
QLineEdit#option { font-weight: 600; }
QComboBox { font-weight: 400; }
QLabel#hero {
    background: transparent;
    border: none;
    padding: 4px 0px 0px 0px;
}
QLabel#tagline {
    background: transparent;
    border: none;
    color: #B04A6B;
    font-size: 11px;
    font-weight: bold;
    margin-top: -4px;
    padding: 0px 0px 2px 2px;
}
QWidget#panel {
    background: rgba(253, 227, 222, 0.52);
    border: 3px solid rgba(255, 255, 255, 0.92);
    border-radius: 26px;
}
QWidget#panel[variant="peach"] { background: rgba(253, 227, 222, 0.52); }
QWidget#panel[variant="blue"] { background: rgba(220, 239, 247, 0.52); }
QWidget#panel[variant="mint"] { background: rgba(226, 247, 226, 0.52); }
QWidget#panel[variant="lilac"] { background: rgba(237, 233, 250, 0.52); }
QWidget#panel[variant="white"] { background: rgba(255, 255, 255, 0.55); }
QLabel#chip {
    background: rgba(255, 255, 255, 0.55);
    border: 3px solid rgba(255, 255, 255, 0.92);
    border-radius: 16px;
    padding: 4px 8px;
    color: #4A2C6D;
    font-weight: bold;
}
QLabel#info {
    background: rgba(255, 255, 255, 0.55);
    border: 3px solid rgba(255, 255, 255, 0.92);
    border-radius: 18px;
    padding: 8px 16px;
    color: #4A2C6D;
    font-weight: 600;
}
QPushButton {
    background: #FFFFFF;
    border: 3px solid #E6E6FA;
    border-radius: 18px;
    padding: 8px 16px;
    min-height: 18px;
    color: #4A2C6D;
    font-weight: 700;
}
QPushButton:hover { background: #FFF8F2; border-color: #FFFFFF; }
QPushButton:pressed { background: #F3E8FF; }
QPushButton:focus { border: 2px solid #4A2C6D; }
QPushButton:disabled {
    color: #6B5585;
    background: rgba(255, 255, 255, 0.75);
    border-color: rgba(255, 255, 255, 0.75);
}
QPushButton#primary {
    background: #C22E63;
    border: 3px solid #FFFFFF;
    color: #FFFFFF;
    font-weight: 800;
}
QPushButton#primary:hover { background: #A82655; border-color: #FFFFFF; }
QPushButton#primary:pressed { background: #8F1F49; border-color: #FFFFFF; }
QPushButton#primary:disabled {
    background: rgba(255, 255, 255, 0.75);
    color: #6B5585;
}
QPushButton#accent {
    background: #2F7D4F;
    border: 3px solid #FFFFFF;
    color: #FFFFFF;
    font-weight: 800;
}
QPushButton#accent:hover { background: #276B43; border-color: #FFFFFF; }
QPushButton#accent:pressed { background: #1F5A37; border-color: #FFFFFF; }
QPushButton#accent:disabled {
    background: rgba(255, 255, 255, 0.75);
    color: #6B5585;
}
QPushButton#danger {
    background: #B4233A;
    border: 3px solid #FFFFFF;
    color: #FFFFFF;
    font-weight: 800;
}
QPushButton#danger:hover { background: #9C1D31; border-color: #FFFFFF; }
QPushButton#danger:pressed { background: #851829; border-color: #FFFFFF; }
QPushButton#danger:disabled {
    background: rgba(255, 255, 255, 0.75);
    color: #6B5585;
}
QPushButton#secondary {
    background: rgba(255, 255, 255, 0.55);
    border: 3px solid rgba(255, 255, 255, 0.92);
    color: #4A2C6D;
}
QPushButton#secondary:hover { background: rgba(255, 248, 242, 0.85); border-color: #FFFFFF; }
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    min-height: 20px;
    background: rgba(255, 255, 255, 0.62);
    border: 3px solid rgba(255, 255, 255, 0.92);
    border-radius: 16px;
    padding: 8px 16px;
    color: #4A2C6D;
    placeholder-text-color: #6B5585;
    selection-background-color: #C22E63;
    selection-color: #FFFFFF;
}
QLineEdit:focus, QComboBox:focus,
QSpinBox:focus, QDoubleSpinBox:focus {
    border: 3px solid #C22E63;
    background: rgba(255, 255, 255, 0.88);
}
QComboBox::drop-down {
    background: #FDE3DE;
    border: none;
    border-left: 3px solid #FFFFFF;
    border-top-right-radius: 13px;
    border-bottom-right-radius: 13px;
    width: 28px;
}
QComboBox::down-arrow {
    image: url({arrow});
    width: 16px;
    height: 16px;
}
QSpinBox::up-button, QDoubleSpinBox::up-button,
QSpinBox::down-button, QDoubleSpinBox::down-button {
    background: #FDE3DE;
    border: none;
    border-left: 3px solid #FFFFFF;
    width: 24px;
}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {
    image: url({up});
    width: 12px;
    height: 12px;
}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {
    image: url({arrow});
    width: 12px;
    height: 12px;
}
QComboBox QAbstractItemView {
    background: #FFFFFF;
    color: #4A2C6D;
    selection-background-color: #C22E63;
    selection-color: #FFFFFF;
    border: 3px solid #E6E6FA;
    border-radius: 12px;
}
QListWidget#nav {
    background: rgba(230, 230, 250, 0.50);
    border: 3px solid rgba(255, 255, 255, 0.92);
    border-radius: 26px;
    padding: 8px;
    color: #4A2C6D;
    selection-background-color: #FFFFFF;
    selection-color: #4A2C6D;
    outline: 0;
}
QListWidget#nav::item {
    padding: 8px 16px;
    font-weight: 600;
    border-radius: 20px;
    color: #4A2C6D;
}
QListWidget#nav::item:selected,
QListWidget#nav::item:selected:active,
QListWidget#nav::item:selected:!active {
    background: rgba(255, 255, 255, 0.88);
    color: #4A2C6D;
}
QListWidget#nav::item:hover:!selected { background: rgba(255, 255, 255, 0.45); }
QListWidget {
    background: rgba(255, 255, 255, 0.45);
    border: 3px solid rgba(255, 255, 255, 0.92);
    border-radius: 18px;
    padding: 8px;
    color: #4A2C6D;
}
QListWidget#glass {
    background: rgba(255, 255, 255, 0.45);
    border: 3px solid rgba(255, 255, 255, 0.92);
    border-radius: 18px;
    padding: 8px;
}
QListWidget:focus { border: 2px solid #4A2C6D; outline: 0; }
QListWidget::item:focus { outline: 0; }
QListWidget::item { padding: 8px; border-radius: 12px; }
QListWidget::item:selected { background: #C22E63; color: #FFFFFF; }
QListWidget::item:hover { background: rgba(255, 255, 255, 0.85); }
QListWidget::indicator {
    width: 16px;
    height: 16px;
    background: #FFFFFF;
    border: 2px solid #B9A8D9;
    border-radius: 5px;
}
QListWidget::indicator:checked {
    background: #C22E63;
    border: 2px solid #C22E63;
    image: url({check});
}
QPlainTextEdit {
    background: rgba(255, 255, 255, 0.62);
    border: 3px solid rgba(255, 255, 255, 0.92);
    border-radius: 18px;
    color: #4A2C6D;
    font-family: {mono_font};
    padding: 8px;
}
QProgressBar {
    background: rgba(255, 255, 255, 0.55);
    border: 3px solid rgba(255, 255, 255, 0.92);
    border-radius: 14px;
    height: 16px;
    text-align: center;
    color: #4A2C6D;
    font-weight: 700;
}
QProgressBar::chunk {
    background: #C22E63;
    border-radius: 11px;
}
QSlider { min-height: 28px; }
QSlider::groove:horizontal {
    background: #D8CFF2;
    border: none;
    height: 8px;
    border-radius: 4px;
}
QSlider::sub-page:horizontal {
    background: #C22E63;
    border-radius: 4px;
}
QSlider::add-page:horizontal {
    background: #D8CFF2;
    border-radius: 4px;
}
QSlider::handle:horizontal {
    background: #C22E63;
    border: 3px solid #FFFFFF;
    width: 24px;
    height: 24px;
    margin: -9px 0px;
    border-radius: 12px;
}
QSlider::handle:horizontal:hover { background: #A82655; }
QCheckBox, QRadioButton { spacing: 8px; font-weight: 600; }
QCheckBox::indicator, QRadioButton::indicator {
    width: 18px; height: 18px;
    background: #FFFFFF;
    border: 2px solid #B9A8D9;
    border-radius: 6px;
}
QRadioButton::indicator { border-radius: 10px; }
QCheckBox::indicator:checked, QRadioButton::indicator:checked {
    background: #C22E63;
    border-color: #C22E63;
    image: url({check});
}
QDialog, QMessageBox { background: #FFF3E8; color: #4A2C6D; }
QMessageBox QLabel { color: #4A2C6D; font-size: 13px; }
QMessageBox QPushButton { min-width: 96px; }
QScrollBar:vertical {
    background: transparent;
    width: 12px;
    margin: 0px;
    border: none;
}
QScrollBar::handle:vertical {
    background: rgba(107, 85, 133, 0.45);
    border-radius: 6px;
    min-height: 30px;
}
QScrollBar::handle:vertical:hover {
    background: rgba(107, 85, 133, 0.70);
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    background: transparent;
    height: 0px;
    border: none;
}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: transparent;
}
QScrollArea { background: transparent; border: none; }
QStatusBar { background: transparent; color: #6B5585; font-weight: 700; }
QStatusBar::item { border: none; }
QMenu {
    background: #FFFFFF;
    color: #4A2C6D;
    border: 3px solid #E6E6FA;
    border-radius: 16px;
    padding: 8px;
}
QMenu::item {
    background: transparent;
    color: #4A2C6D;
    padding: 8px 24px 8px 32px;
    border-radius: 10px;
}
QMenu::item:selected {
    background: #C22E63;
    color: #FFFFFF;
}
QMenu::item:disabled {
    background: transparent;
    color: #8A76A3;
}
QMenu::separator {
    height: 2px;
    background: #EDE9FA;
    margin: 4px 8px;
}
QMenu::icon {
    padding-left: 8px;
}
QMenu::indicator {
    width: 16px;
    height: 16px;
    margin-left: 8px;
}
QToolTip {
    background: #FFFFFF;
    color: #4A2C6D;
    border: 2px solid #E6E6FA;
    border-radius: 10px;
    padding: 8px;
}
"""


def _asset_path(name: str) -> str:
    """Absolute path of a bundled GUI asset, or "" if missing.

    Dev runs find it next to this file; a one-file PyInstaller
    bundle finds it under sys._MEIPASS (see cut2clip.spec datas).
    """
    here = Path(__file__).resolve().parent
    candidates = [here / name]
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        candidates.append(Path(meipass) / "src" / "gui" / name)
    for candidate in candidates:
        if candidate.is_file():
            return candidate.as_posix()
    return ""


def _arrow_path() -> str:
    return _asset_path("down-arrow.png")


def _up_path() -> str:
    return _asset_path("up-arrow.png")


def _check_path() -> str:
    return _asset_path("check.png")


def _available_font(*preferred: str, fixed: bool = False) -> str:
    """Return one installed family; Qt QSS does not support CSS lists."""
    families = {family.casefold(): family
                for family in QFontDatabase.families()}
    for name in preferred:
        if name.casefold() in families:
            return families[name.casefold()]
    font_type = (QFontDatabase.SystemFont.FixedFont if fixed
                 else QFontDatabase.SystemFont.GeneralFont)
    system = QFontDatabase.systemFont(font_type).family()
    if system.casefold() in families:
        return families[system.casefold()]
    # System aliases ("Sans Serif", "monospace") are not real
    # installed families; fall back to a widely installed one.
    for name in (("DejaVu Sans Mono", "Liberation Mono") if fixed
                 else ("DejaVu Sans", "Liberation Sans", "Noto Sans")):
        if name.casefold() in families:
            return families[name.casefold()]
    return system


def logo_pixmap() -> QPixmap:
    """The header logo (rounded corners baked in), or null if missing."""
    path = _asset_path("logo.png")
    return QPixmap(path) if path else QPixmap()


def apply_theme(app) -> None:
    """Apply the Cut2Clip theme to a QApplication."""
    sheet = STYLE.replace(
        "{body_font}", f'"{_available_font("Nunito", "Segoe UI", "Arial")}"')
    sheet = sheet.replace(
        "{heading_font}",
        f'"{_available_font("Fredoka", "Nunito", "Segoe UI", "Arial")}"')
    sheet = sheet.replace(
        "{mono_font}",
        f'"{_available_font("Consolas", "Courier New", fixed=True)}"')
    sheet = sheet.replace("{arrow}", _arrow_path())
    sheet = sheet.replace("{up}", _up_path())
    sheet = sheet.replace("{check}", _check_path())
    app.setStyleSheet(sheet)
