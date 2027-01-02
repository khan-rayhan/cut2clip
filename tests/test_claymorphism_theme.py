"""Claymorphism final theme + accessibility/close fixes (2026-12-13)."""
import os, re, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
PySide6 = pytest.importorskip("PySide6")
from PySide6.QtCore import QThread
from PySide6.QtWidgets import QApplication
from src.gui.theme import STYLE, apply_theme

def _app():
    return QApplication.instance() or QApplication([])

def _lum(hexc):
    h = hexc.lstrip('#')
    rgb = [int(h[i:i+2], 16)/255 for i in (0, 2, 4)]
    f = lambda c: c/12.92 if c <= 0.03928 else ((c+0.055)/1.055)**2.4
    r, g, b = [f(c) for c in rgb]
    return 0.2126*r + 0.7152*g + 0.0722*b

def _contrast(a, b):
    l1, l2 = sorted([_lum(a), _lum(b)], reverse=True)
    return (l1+0.05)/(l2+0.05)

def _rule(sheet, selector):
    m = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", sheet)
    assert m, selector
    return m.group(1)

def test_claymorphism_palette_and_shape():
    sheet = STYLE
    # Glass panels: same pastel hues, translucent so the ambient
    # glow painted by the main window shows through.
    assert "#FFF3E8" in sheet
    for fill in ("rgba(253, 227, 222, 0.52)", "rgba(220, 239, 247, 0.52)",
                 "rgba(226, 247, 226, 0.52)", "rgba(237, 233, 250, 0.52)"):
        assert fill in sheet
    assert "border: 3px solid rgba(255, 255, 255, 0.92)" in sheet
    assert "border-radius: 26px" in sheet
    # Font families are resolved at runtime; the raw stylesheet keeps
    # placeholders so it can choose fonts installed on the current system.
    assert "{heading_font}" in sheet and "{body_font}" in sheet
    assert "qfluentwidgets" not in sheet.lower()

def test_primary_and_accent_contrast():
    for selector in ("QPushButton#primary", "QPushButton#accent",
                     "QPushButton#danger"):
        rule = _rule(STYLE, selector)
        bg = re.search(r"background:\s*(#[0-9A-Fa-f]{6})", rule).group(1)
        assert _contrast(bg, "#FFFFFF") >= 4.5, (selector, bg)

def test_focus_ring_and_disabled_contrast():
    assert "QPushButton:focus" in STYLE
    assert "QListWidget:focus" in STYLE
    assert re.search(r"QPushButton:focus[^}]*border:\s*2px solid", STYLE)
    rule = _rule(STYLE, "QPushButton:disabled")
    fg = re.search(r"color:\s*(#[0-9A-Fa-f]{6})", rule).group(1)
    assert _contrast(fg, "#FFFFFF") >= 4.5
    assert "placeholder-text-color" in STYLE

def test_context_menu_is_readable_claymorphism():
    menu = _rule(STYLE, "QMenu")
    assert "background: #FFFFFF" in menu
    assert "color: #4A2C6D" in menu
    assert "border-radius: 16px" in menu
    selected = _rule(STYLE, "QMenu::item:selected")
    assert "background: #C22E63" in selected
    assert "color: #FFFFFF" in selected
    disabled = _rule(STYLE, "QMenu::item:disabled")
    fg = re.search(r"color:\s*(#[0-9A-Fa-f]{6})", disabled).group(1)
    assert _contrast(fg, "#FFFFFF") >= 3.0

def test_section_heading_and_empty_state(tmp_path):
    from src.gui.main_window import MainWindow
    from src.highlights import ClipWindow
    app = _app(); apply_theme(app)
    window = MainWindow(settings_org="ShortsAppTest", settings_app="ClayTest")
    try:
        assert window._flow_sections[0][1].objectName() == "section"
        assert "QLabel#section" in STYLE
        assert not window.windows_empty_label.isHidden()
        assert "Detect" in window.windows_empty_label.text()
        window._on_windows([ClipWindow(start=1.0, end=41.0, peak_time=20.0,
                                        score=0.9, source="heatmap")])
        assert window.windows_empty_label.isHidden()
        window.windows_list.clear()
        window._refresh_windows_empty_state()
        assert not window.windows_empty_label.isHidden()
    finally:
        window.close(); app.processEvents()

def test_close_waits_for_background_workers():
    from src.gui.main_window import MainWindow
    app = _app(); apply_theme(app)
    window = MainWindow(settings_org="ShortsAppTest", settings_app="ClayClose")
    class Slow(QThread):
        def run(self):
            time.sleep(0.6)
    worker = Slow(); window._workers.append(worker); worker.start()
    start = time.monotonic()
    window.close(); app.processEvents()
    assert time.monotonic() - start >= 0.5
    assert not worker.isRunning()
