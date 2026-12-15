"""v2 last features, GUI side: the Custom caption panel, the
keyframe buttons and drag, and both values reaching the worker.
Runs offscreen.
"""

import os
import time
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

PySide6 = pytest.importorskip("PySide6")
from PySide6.QtCore import QPoint, QSettings, Qt, QThread, Signal  # noqa: E402
from PySide6.QtGui import QColor, QFont  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from src.gui.main_window import MainWindow  # noqa: E402
from src.highlights import ClipWindow  # noqa: E402

DEMO = "/home/hatch/workspace/shorts-app/demo/rick-vertical-15s.mp4"


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _window(app_name="TestKeyframesCaptions"):
    return MainWindow(settings_org="ShortsAppTest", settings_app=app_name)


def _wait_for(condition, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        QApplication.processEvents()
        if condition():
            return True
        time.sleep(0.05)
    return condition()


def _select_demo_clip(window):
    """A finished VOD clip selected, so the preview and the
    reframe/keyframe controls are live."""
    window._clip_sources[DEMO] = {
        "source": DEMO, "start": 0.0, "end": 15.0, "reframe": True}
    window.outputs_list.addItem(DEMO)
    window.outputs_list.setCurrentRow(0)


class _CapturingWorker(QThread):
    """A VodClipWorker stand-in that records its kwargs and
    finishes at once."""
    progress = Signal(str)
    progress_pct = Signal(int, str)
    finished_file = Signal(str)
    failed = Signal(str)
    cancelled = Signal()

    def cancel(self):
        self.cancelled.emit()
    created = []

    def __init__(self, url, start, end, out_path, model="tiny",
                 caption_style="hormozi", device="auto",
                 performance_mode="auto", aspect="vertical",
                 caption_language=None, effects="none",
                 music_path=None, music_volume=0.25,
                 framing_offset=0.0, framing_zoom=1.0,
                 framing_keyframes=None, caption_custom=None,
                 manual_layout=None):
        super().__init__()
        self.out_path = out_path
        _CapturingWorker.created.append({
            "caption_style": caption_style,
            "caption_custom": caption_custom,
            "manual_layout": manual_layout,
            "framing_keyframes": framing_keyframes,
            "framing_offset": framing_offset,
            "framing_zoom": framing_zoom})

    def run(self):
        self.finished_file.emit(self.out_path)


def test_font_combo_fallback_when_no_system_fonts(app):
    """The Custom font picker is never empty: when the system
    font database reports no families (Windows offscreen in
    CI) it falls back to a fixed name list, and picking a
    fallback name round-trips verbatim."""
    from src.gui.main_window import _FontComboBox

    combo = _FontComboBox()
    assert combo.count() > 0  # real font database on this machine
    # Simulate the empty-database case.
    combo.clear()
    assert combo.count() == 0
    combo._font_fallback = True
    combo.addItems(list(_FontComboBox.FALLBACK_FONTS))
    assert combo.count() == len(_FontComboBox.FALLBACK_FONTS)
    combo.setCurrentFont(QFont("Times New Roman"))
    assert combo.currentFont().family() == "Times New Roman"
    combo.setCurrentFont(QFont("Arial"))
    assert combo.currentFont().family() == "Arial"


def test_custom_panel_shows_for_custom_only(app):
    window = _window("TestCustomPanel")
    assert window.caption_combo.findData("custom") >= 0
    assert window.caption_custom_panel.isHidden()
    window.caption_combo.setCurrentIndex(
        window.caption_combo.findData("custom"))
    assert not window.caption_custom_panel.isHidden()
    window.caption_combo.setCurrentIndex(
        window.caption_combo.findData("neon"))
    assert window.caption_custom_panel.isHidden()
    window.close()


def test_colour_picker_updates_custom_value(app):
    window = _window("TestColourPicker")
    with mock.patch(
            "src.gui.main_window.QColorDialog.getColor",
            return_value=QColor("#123456")):
        window._on_pick_colour("primary")
    assert window._custom_primary == "#123456"
    assert "#123456" in window.custom_primary_button.styleSheet()
    # Cancelling (invalid colour) changes nothing.
    with mock.patch(
            "src.gui.main_window.QColorDialog.getColor",
            return_value=QColor()):
        window._on_pick_colour("primary")
    assert window._custom_primary == "#123456"
    window.close()


def test_custom_settings_roundtrip(app):
    org, name = "ShortsAppTest", "TestCustomRoundtrip"
    QSettings(org, name).clear()
    first = MainWindow(settings_org=org, settings_app=name)
    first.caption_combo.setCurrentIndex(
        first.caption_combo.findData("custom"))
    families = [first.custom_font_combo.itemText(i)
                for i in range(first.custom_font_combo.count())]
    assert families, "no system fonts for the font picker"
    pick = next(f for f in families
                if f != first.custom_font_combo.currentFont().family())
    first.custom_font_combo.setCurrentFont(QFont(pick))
    first.custom_size_spin.setValue(80)
    first._custom_primary = "#123456"
    first._custom_highlight = "#654321"
    first._custom_outline = "#112233"
    first.custom_outline_spin.setValue(7)
    first.custom_blur_spin.setValue(2.5)
    first._save_settings()
    first.close()
    second = MainWindow(settings_org=org, settings_app=name)
    assert second.caption_combo.currentData() == "custom"
    assert not second.caption_custom_panel.isHidden()
    assert second.custom_font_combo.currentFont().family() == pick
    assert second.custom_size_spin.value() == 80
    assert second._custom_primary == "#123456"
    assert second._custom_highlight == "#654321"
    assert second._custom_outline == "#112233"
    assert second.custom_outline_spin.value() == 7
    assert second.custom_blur_spin.value() == 2.5
    assert second._custom_caption_dict()["size"] == 80
    second.close()


def test_custom_caption_dict_is_none_for_presets(app):
    window = _window("TestCustomDict")
    window.caption_combo.setCurrentIndex(
        window.caption_combo.findData("hormozi"))
    assert window._custom_caption_dict() is None
    window.caption_combo.setCurrentIndex(
        window.caption_combo.findData("custom"))
    custom = window._custom_caption_dict()
    assert custom["size"] == 64
    assert custom["primary"] == "#FFFFFF"
    assert custom["blur"] == 0.0
    window.close()


def test_keyframe_add_clear_and_label(app):
    if not os.path.isfile(DEMO):
        pytest.skip("demo clip not in repo (demo/ is not pushed)")
    window = _window("TestKeyframeButtons")
    _select_demo_clip(window)
    assert window.add_keyframe_button.isEnabled()
    assert not window.clear_keyframes_button.isEnabled()
    window._on_add_keyframe()
    assert len(window._keyframes) == 1
    assert window.keyframe_label.text().startswith("1 keyframe:")
    assert window.preview._strip._times == [window._keyframes[0][0]]
    assert window.clear_keyframes_button.isEnabled()
    window._on_clear_keyframes()
    assert window._keyframes == []
    assert window.keyframe_label.text().startswith("No keyframes")
    assert window.preview._strip._times == []
    window.close()


def test_keyframe_drag_sets_keyframe_at_playhead(app):
    window = _window("TestKeyframeDrag")
    _select_demo_clip(window)
    window.show()
    _wait_for(lambda: window.preview._area.width() > 0)
    area = window.preview._area
    assert area.width() > 0
    start_x = int(area.width() * 0.7)
    end_x = int(area.width() * 0.3)
    y = area.height() // 2
    QTest.mousePress(area, Qt.MouseButton.LeftButton, pos=QPoint(start_x, y))
    QTest.mouseRelease(area, Qt.MouseButton.LeftButton, pos=QPoint(end_x, y))
    assert len(window._keyframes) == 1
    time_s, offset, zoom = window._keyframes[0][:3]
    # Dragged left by 40% of the width: the crop pans right by
    # the same fraction.
    assert abs(offset - 0.4) < 0.01, f"offset {offset}"
    assert zoom == 1.0
    assert 0.0 <= time_s <= 15.0
    assert window.keyframe_label.text().startswith("1 keyframe:")
    window.close()


def test_reframe_passes_keyframes_and_custom_to_worker(app, tmp_path):
    window = _window("TestKeyframeReframe")
    window.out_edit.setText(str(tmp_path))
    _select_demo_clip(window)
    window.caption_combo.setCurrentIndex(
        window.caption_combo.findData("custom"))
    window.custom_size_spin.setValue(80)
    window._on_add_keyframe()
    assert len(window._keyframes) == 1
    _CapturingWorker.created.clear()
    with mock.patch("src.gui.main_window.VodClipWorker",
                    _CapturingWorker):
        window._on_reframe()
        ok = _wait_for(lambda: window.outputs_list.count() == 2,
                       timeout=10.0)
    assert ok, "reframed clip never finished"
    captured = _CapturingWorker.created[0]
    assert captured["framing_keyframes"] == window._keyframes
    assert captured["caption_style"] == "custom"
    assert captured["caption_custom"]["size"] == 80
    window.close()


def test_normal_run_passes_no_custom_for_presets(app, tmp_path):
    window = _window("TestRunPreset")
    window.out_edit.setText(str(tmp_path))
    window._current_url = "https://example.invalid/x"
    _CapturingWorker.created.clear()
    with mock.patch("src.gui.main_window.VodClipWorker",
                    _CapturingWorker):
        window._start_processing([
            ClipWindow(start=0.0, end=15.0, peak_time=7.0,
                       score=0.9, source="audio")])
        ok = _wait_for(lambda: window.outputs_list.count() == 1,
                       timeout=10.0)
    assert ok
    captured = _CapturingWorker.created[0]
    assert captured["caption_style"] == "hormozi"
    assert captured["caption_custom"] is None
    assert captured["framing_keyframes"] is None
    window.close()
