"""Professional window chrome: icon, taskbar identity, DWM colours.

The exe already embeds packaging/icon.ico, but Qt never set a
window icon, so the title bar / taskbar fell back to a generic
small glyph. This module loads the bundled app icon artwork as a
multi-size QIcon, gives Windows a stable AppUserModelID (so the
taskbar groups/pins Cut2Clip under its own icon instead of a
generic Python host), and on Windows 11 asks DWM for a cream
caption bar with plum text and rounded corners matching the
Claymorphism page. Every native call is guarded: on other
platforms, older Windows, or any failure it is a silent no-op.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPixmap

APP_USER_MODEL_ID = "RayhanKhan.Cut2Clip.1"
ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)

# Claymorphism page / text colours (see theme.py).
CAPTION_COLOUR = "#FFF3E8"   # warm cream page
CAPTION_TEXT_COLOUR = "#4A2C6D"  # deep plum
BORDER_COLOUR = "#F3D9CF"    # soft peach edge

# DWMWA_* attribute ids (Windows 11 22000+ for the colour ones).
_DWMWA_WINDOW_CORNER_PREFERENCE = 33
_DWMWA_BORDER_COLOR = 34
_DWMWA_CAPTION_COLOR = 35
_DWMWA_TEXT_COLOR = 36
_DWMWCP_ROUND = 2


def _icon_candidates() -> list[Path]:
    """Icon files in preference order, source and frozen layouts.

    The native multi-size .ico comes first: Windows taskbar /
    Alt-Tab pick the exact size from it, where a QIcon built
    only from scaled PNG pixmaps can fall back to a generic
    glyph. The spec bundles both files under ``src/gui``.
    """
    here = Path(__file__).resolve().parent
    roots = [here]
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        roots.append(Path(meipass) / "src" / "gui")
        roots.append(Path(meipass))
    if getattr(sys, "frozen", False):
        roots.append(Path(sys.executable).resolve().parent)
    candidates: list[Path] = []
    for root in roots:
        candidates.append(root / "icon.ico")
    # Source checkout: packaging artwork beside src/.
    candidates.append(here.parents[1] / "packaging" / "icon.ico")
    for root in roots:
        candidates.append(root / "app-icon.png")
    unique: list[Path] = []
    for candidate in candidates:
        if candidate not in unique:
            unique.append(candidate)
    return unique


def _icon_path() -> str:
    for candidate in _icon_candidates():
        if candidate.is_file():
            return candidate.as_posix()
    return ""


def app_icon() -> QIcon:
    """Multi-size app icon for title bar, taskbar and Alt-Tab."""
    for candidate in _icon_candidates():
        if not candidate.is_file():
            continue
        path = candidate.as_posix()
        if path.lower().endswith(".ico"):
            icon = QIcon(path)
            if not icon.isNull() and icon.availableSizes():
                return icon
            continue  # no .ico plugin here; try the PNG next
        source = QPixmap(path)
        if source.isNull():
            continue
        icon = QIcon()
        for size in ICON_SIZES:
            icon.addPixmap(source.scaled(
                size, size, Qt.KeepAspectRatio,
                Qt.SmoothTransformation))
        return icon
    return QIcon()


def _colorref(hex_colour: str) -> int:
    """#RRGGBB -> Windows COLORREF (0x00BBGGRR)."""
    value = hex_colour.lstrip("#")
    r, g, b = (int(value[i:i + 2], 16) for i in (0, 2, 4))
    return (b << 16) | (g << 8) | r


def set_app_user_model_id() -> bool:
    """Stable taskbar identity on Windows; no-op elsewhere.

    Must run before the first window is created.
    """
    if not sys.platform.startswith("win"):
        return False
    try:
        import ctypes
        result = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            APP_USER_MODEL_ID)
        return result == 0
    except Exception:
        return False


def apply_dwm_titlebar(window) -> bool:
    """Cream caption + plum text + rounded corners (Win11).

    Returns True when at least one attribute was accepted.
    Safe no-op on non-Windows / older Windows / any failure.
    """
    if not sys.platform.startswith("win"):
        return False
    try:
        import ctypes
        hwnd = int(window.winId())
        if not hwnd:
            return False
        dwm = ctypes.windll.dwmapi
        attrs = (
            (_DWMWA_WINDOW_CORNER_PREFERENCE, _DWMWCP_ROUND),
            (_DWMWA_CAPTION_COLOR, _colorref(CAPTION_COLOUR)),
            (_DWMWA_TEXT_COLOR, _colorref(CAPTION_TEXT_COLOUR)),
            (_DWMWA_BORDER_COLOR, _colorref(BORDER_COLOUR)),
        )
        applied = False
        for attr, value in attrs:
            c_value = ctypes.c_uint(value)
            hr = dwm.DwmSetWindowAttribute(
                ctypes.c_void_p(hwnd), ctypes.c_uint(attr),
                ctypes.byref(c_value), ctypes.sizeof(c_value))
            applied = applied or hr == 0
        return applied
    except Exception:
        return False
