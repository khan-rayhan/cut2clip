"""Professional window chrome: icon, taskbar ID, DWM colours."""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication  # noqa: E402

from src.gui import window_chrome  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def _app():
    return QApplication.instance() or QApplication([])


def test_app_icon_is_multi_size():
    _app()
    icon = window_chrome.app_icon()
    assert not icon.isNull()
    sizes = {(s.width(), s.height()) for s in icon.availableSizes()}
    assert (16, 16) in sizes and (32, 32) in sizes and (256, 256) in sizes


def test_icon_asset_bundled_in_spec():
    assert (ROOT / "src/gui/app-icon.png").is_file()
    assert "app-icon.png" in (ROOT / "cut2clip.spec").read_text()


def test_icon_fills_whole_shape_no_blank_space():
    # The artwork is cropped tight to its bounds: alpha touches
    # every edge, so no blank padding sits around the shape.
    from PIL import Image
    for rel in ("src/gui/app-icon.png", "packaging/icon.png"):
        im = Image.open(ROOT / rel).convert("RGBA")
        assert im.getchannel("A").getbbox() == (0, 0, *im.size), rel
    ico = Image.open(ROOT / "packaging/icon.ico")
    sizes = set(ico.info.get("sizes", []))
    assert {(16, 16), (24, 24), (32, 32), (48, 48),
            (64, 64), (128, 128), (256, 256)} <= sizes
    assert "SetupIconFile=icon.ico" in (
        ROOT / "packaging/installer.iss").read_text()
    assert "packaging\" / \"icon.ico\"" in (
        ROOT / "cut2clip.spec").read_text()


def test_colorref_is_bgr():
    assert window_chrome._colorref("#FFF3E8") == 0xE8F3FF
    assert window_chrome._colorref("#4A2C6D") == 0x6D2C4A


def test_native_calls_are_safe_noops_off_windows():
    if sys.platform.startswith("win"):
        return
    _app()
    from PySide6.QtWidgets import QMainWindow
    assert window_chrome.set_app_user_model_id() is False
    assert window_chrome.apply_dwm_titlebar(QMainWindow()) is False


def test_main_window_has_icon():
    _app()
    from src.gui.main_window import MainWindow
    window = MainWindow(settings_org="Cut2ClipTest",
                        settings_app="WindowChrome")
    try:
        assert not window.windowIcon().isNull()
        from src import __version__
        assert window.windowTitle() == f"Cut2Clip v{__version__}"
        assert window.minimumWidth() >= 700
    finally:
        window.close()
