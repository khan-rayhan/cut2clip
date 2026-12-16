"""UI consistency across every tab/option (2026-12-16 audit)."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
PySide6 = pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402
from src.gui.main_window import MainWindow  # noqa: E402
from src.gui.theme import STYLE, apply_theme  # noqa: E402


@pytest.fixture(scope="module")
def app():
    a = QApplication.instance() or QApplication([])
    apply_theme(a)
    return a


def _window(app):
    w = MainWindow(settings_org="ShortsAppTest", settings_app="TestUI")
    w.resize(1180, 820)
    w.show()
    app.processEvents()
    return w


def test_preset_cards_not_clipped(app):
    w = _window(app)
    for step in (3, 4):  # Caption, Effects
        w.wizard_stack.setCurrentIndex(step)
        app.processEvents()
        cards = (w.caption_card_buttons if step == 3
                 else w.effects_card_buttons)
        for btn in cards.values():
            assert btn.height() >= 86, (step, btn.accessibleName(),
                                        btn.height())
    w.close()


def test_slider_and_dialog_theme(app):
    assert "QSlider::sub-page" in STYLE
    assert "QDialog" in STYLE
    assert "QCheckBox::indicator" in STYLE


def test_live_monitor_labelled_panel(app):
    w = _window(app)
    texts = [lb.text() for lb in w.live_tab.findChildren(QLabel)]
    assert "Live Monitor" in texts
    assert "Monitor log" in texts
    assert "Live clips" in texts
    assert w.live_log.placeholderText()
    w.close()


def test_wizard_panel_fills_page(app):
    w = _window(app)
    w.wizard_stack.setCurrentIndex(0)
    app.processEvents()
    page_h = w.wizard_stack.height()
    assert w.step1_panel.height() > page_h * 0.7
    w.close()
