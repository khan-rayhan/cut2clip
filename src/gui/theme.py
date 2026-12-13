"""Claymorphism theme for the Cut2Clip GUI (final, 2026-12-13).

Puffy pastel panels (peach / baby blue / mint / lilac) with
thick white borders and 26px rounded corners on a warm cream
page, deep-plum text, and a darkened pink primary (#C22E63,
5.43:1 on white — the preview pink #E85D8A is only 3.3:1).
Fonts are Fredoka/Nunito with Segoe UI fallback; no fonts are
bundled. Plain PySide6 QSS only. The main window paints the
cream page and soft clay shadows behind panels; panel fills
come from this sheet via the ``variant`` dynamic property.
"""

import sys
from pathlib import Path

from PySide6.QtGui import QPixmap

STYLE = """
QMainWindow, QWidget {
    background: transparent;
    color: #4A2C6D;
    font-family: "Nunito", "Segoe UI", sans-serif;
    font-size: 13px;
}
QMainWindow { background: #FFF3E8; }
QLabel { color: #4A2C6D; background: transparent; }
QLabel#muted { color: #6B5585; }
QLabel#section {
    font-family: "Fredoka", "Nunito", "Segoe UI", sans-serif;
    font-size: 16px;
    font-weight: bold;
    color: #4A2C6D;
}
QLabel#option { font-weight: bold; color: #4A2C6D; }
QLineEdit#option { font-weight: bold; }
QComboBox { font-weight: bold; }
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
    background: #FDE3DE;
    border: 3px solid #FFFFFF;
    border-radius: 26px;
}
QWidget#panel[variant="peach"] { background: #FDE3DE; }
QWidget#panel[variant="blue"] { background: #DCEFF7; }
QWidget#panel[variant="mint"] { background: #E2F7E2; }
QWidget#panel[variant="lilac"] { background: #EDE9FA; }
QWidget#panel[variant="white"] { background: #FFFFFF; }
QLabel#chip {
    background: #FFFFFF;
    border: 3px solid #FFFFFF;
    border-radius: 16px;
    padding: 4px 10px;
    color: #4A2C6D;
    font-weight: bold;
}
QLabel#info {
    background: #FFFFFF;
    border: 3px solid #FFFFFF;
    border-radius: 18px;
    padding: 10px 12px;
    color: #4A2C6D;
    font-weight: 600;
}
QPushButton {
    background: #FFFFFF;
    border: 3px solid #E6E6FA;
    border-radius: 18px;
    padding: 9px 20px;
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
QPushButton#secondary {
    background: #FFFFFF;
    border: 3px solid #E6E6FA;
    color: #4A2C6D;
}
QPushButton#secondary:hover { background: #FFF8F2; border-color: #FFFFFF; }
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background: #FFFFFF;
    border: 3px solid #F3D9CF;
    border-radius: 16px;
    padding: 8px 12px;
    color: #4A2C6D;
    placeholder-text-color: #6B5585;
    selection-background-color: #C22E63;
    selection-color: #FFFFFF;
}
QLineEdit:focus, QComboBox:focus,
QSpinBox:focus, QDoubleSpinBox:focus {
    border: 3px solid #C22E63;
    background: #FFFFFF;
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
    background: #E6E6FA;
    border: 3px solid #FFFFFF;
    border-radius: 26px;
    padding: 8px;
    color: #4A2C6D;
}
QListWidget#nav::item {
    padding: 12px 10px;
    font-weight: 700;
    border-radius: 18px;
    color: #4A2C6D;
}
QListWidget#nav::item:selected { background: #FFFFFF; color: #4A2C6D; }
QListWidget#nav::item:hover { background: rgba(255, 255, 255, 0.65); }
QListWidget {
    background: rgba(255, 255, 255, 0.75);
    border: 3px solid #FFFFFF;
    border-radius: 18px;
    padding: 6px;
    color: #4A2C6D;
}
QListWidget#glass {
    background: rgba(255, 255, 255, 0.75);
    border: 3px solid #FFFFFF;
    border-radius: 18px;
    padding: 6px;
}
QListWidget:focus { border: 2px solid #4A2C6D; outline: 0; }
QListWidget::item:focus { outline: 0; }
QListWidget::item { padding: 8px 10px; border-radius: 12px; }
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
    background: #FFFFFF;
    border: 3px solid #FFFFFF;
    border-radius: 18px;
    color: #4A2C6D;
    font-family: "Consolas", "Courier New", monospace;
    padding: 8px;
}
QProgressBar {
    background: #FFFFFF;
    border: 3px solid #FFFFFF;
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
QSlider::groove:horizontal {
    background: #FFFFFF;
    border: 2px solid #FFFFFF;
    height: 8px;
    border-radius: 5px;
}
QSlider::handle:horizontal {
    background: #C22E63;
    border: 3px solid #FFFFFF;
    width: 16px;
    height: 16px;
    margin: -6px 0px;
    border-radius: 11px;
}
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
QStatusBar { background: #FFF3E8; color: #6B5585; font-weight: 700; }
QStatusBar::item { border: none; }
QMessageBox { background: #FFF3E8; }
QToolTip {
    background: #FFFFFF;
    color: #4A2C6D;
    border: 2px solid #E6E6FA;
    border-radius: 10px;
    padding: 6px 8px;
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


def background_pixmap() -> QPixmap:
    """The main-window background artwork, or a null pixmap if missing."""
    path = _asset_path("background.jpg")
    return QPixmap(path) if path else QPixmap()


def logo_pixmap() -> QPixmap:
    """The header logo (rounded corners baked in), or null if missing."""
    path = _asset_path("logo.png")
    return QPixmap(path) if path else QPixmap()


_BLURRED_CACHE: dict = {}


def background_blurred_pixmap(radius: int = 14) -> QPixmap:
    """A Gaussian-blurred copy of the background artwork.

    This is the Liquid Glass backdrop: the main window draws the
    blurred artwork behind each glass panel so the streaks turn
    into a soft wash the text can sit on. Falls back to the sharp
    artwork when PIL is unavailable.

    Two speedups, neither visible: the blur runs at half
    resolution (the pixmap is only ever cover-scaled as a soft
    wash, and at half size it differs from the full-size blur
    by 0.24/255 per channel on average, max 5/255), and the
    result is cached — the artwork never changes at runtime,
    so every window after the first reuses it instead of
    re-blurring (~0.4 s each time)."""
    path = _asset_path("background.jpg")
    if not path:
        return QPixmap()
    key = (path, radius)
    cached = _BLURRED_CACHE.get(key)
    if cached is not None:
        return cached
    try:
        import io

        from PIL import Image, ImageFilter

        image = Image.open(path).convert("RGB")
        image = image.resize(
            (max(1, image.width // 2), max(1, image.height // 2)),
            Image.BILINEAR)
        image = image.filter(
            ImageFilter.GaussianBlur(max(1, radius // 2)))
        buf = io.BytesIO()
        image.save(buf, "PNG")
        pix = QPixmap()
        pix.loadFromData(buf.getvalue())
        _BLURRED_CACHE[key] = pix
        return pix
    except Exception:
        return QPixmap(path)


def apply_theme(app) -> None:
    """Apply the Cut2Clip theme to a QApplication."""
    sheet = STYLE.replace("{arrow}", _arrow_path())
    sheet = sheet.replace("{up}", _up_path())
    sheet = sheet.replace("{check}", _check_path())
    app.setStyleSheet(sheet)
