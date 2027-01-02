"""Step-by-step wizard: one job per page in Make Clips."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
PySide6 = pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication  # noqa: E402
from src.gui.main_window import MainWindow  # noqa: E402

@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])

def _window():
    return MainWindow(settings_org="ShortsAppTest", settings_app="TestWizard")

def _on(widget, page):
    p = widget
    while p is not None:
        if p is page:
            return True
        p = p.parentWidget()
    return False

def test_six_steps_in_order(app):
    w = _window()
    assert w.wizard_stack.count() == 6
    assert [b.text() for b in w.wizard_step_buttons] == [
        "1 Source", "2 Detect", "3 Frame", "4 Caption", "5 Effects", "6 Export"]
    titles = [t.text() for _p, t in w._flow_sections]
    assert titles == ["1 — Source", "2 — Detect", "3 — Frame",
                      "4 — Caption", "5 — Effects", "6 — Export"]
    w.close()

def test_controls_on_their_step(app):
    w = _window()
    pages = [w.wizard_stack.widget(i) for i in range(6)]
    assert _on(w.url_edit, pages[0]) and _on(w.detect_button, pages[0])
    assert _on(w.windows_list, pages[1])
    assert _on(w.preview, pages[2]) and _on(w.keyframe_timeline, pages[2])
    assert _on(w.manual_frames, pages[2])
    assert _on(w.caption_combo, pages[3])
    assert _on(w.effects_combo, pages[4]) and _on(w.music_edit, pages[4])
    assert _on(w.thumbnail_button, pages[4])
    assert _on(w.process_button, pages[5]) and _on(w.outputs_list, pages[5])
    w.close()

def test_validation_and_navigation(app):
    w = _window()
    assert w.wizard_stack.currentIndex() == 0
    assert not w.wizard_back_button.isEnabled()
    assert not w.wizard_next_button.isEnabled()  # no source yet
    w.url_edit.setText("https://example.invalid/video")
    assert w.wizard_next_button.isEnabled()
    w.wizard_next_button.click()
    assert w.wizard_stack.currentIndex() == 1
    # Detect step: no windows yet, cannot go forward
    assert not w.wizard_next_button.isEnabled()
    w.windows_list.addItem("clip")
    w._refresh_wizard()
    assert w.wizard_next_button.isEnabled()
    w.wizard_next_button.click()
    assert w.wizard_stack.currentIndex() == 2
    w.wizard_back_button.click()
    assert w.wizard_stack.currentIndex() == 1
    # indicator jump back always allowed, forward past invalid blocked
    w.wizard_step_buttons[0].click()
    assert w.wizard_stack.currentIndex() == 0
    w.close()

def test_step_pills_reflow_narrow(app):
    """Narrow window: full pill labels fit (two rows of three
    on wider Windows fonts, one row where the font allows);
    wide window: one row of six."""
    from PySide6.QtGui import QFontMetrics
    w = _window()
    w.show()
    w.resize(760, 900)
    app.processEvents()
    assert w._wizard_indicator_columns in (3, 6)
    for btn in w.wizard_step_buttons:
        needed = QFontMetrics(btn.font()).horizontalAdvance(
            btn.text()) + 22  # pill padding 8px + border 3px a side
        assert btn.width() >= needed, btn.text()
    w.resize(1280, 900)
    app.processEvents()
    assert w._wizard_indicator_columns == 6
    for btn in w.wizard_step_buttons:
        needed = QFontMetrics(btn.font()).horizontalAdvance(
            btn.text()) + 22
        assert btn.width() >= needed, btn.text()
    w.close()

def test_last_step_has_no_next(app):
    w = _window()
    w.url_edit.setText("x")
    w.windows_list.addItem("clip")
    for _ in range(5):
        w._refresh_wizard()
        w.wizard_next_button.click()
    assert w.wizard_stack.currentIndex() == 5
    assert not w.wizard_next_button.isEnabled()
    assert w.wizard_back_button.isEnabled()
    w.close()
