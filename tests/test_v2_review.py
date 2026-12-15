"""GUI tests for the v2 review step: upload, settings controls,
in-app clip preview (QMediaPlayer) and the reframe re-render.

Run offscreen; the demo clip is a real 15 s file under demo/.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import time
from unittest import mock

import pytest
from PySide6.QtCore import QSettings, QUrl
from PySide6.QtWidgets import QApplication

from src.gui.main_window import MainWindow

DEMO = os.path.join(os.path.dirname(__file__), "..",
                    "demo", "rick-vertical-15s.mp4")
DEMO = os.path.normpath(DEMO)


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    yield application


def _wait_for(condition, timeout=15.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        QApplication.processEvents()
        if condition():
            return True
        time.sleep(0.05)
    return condition()


def _window(name):
    QSettings("ShortsAppTest", name).clear()
    return MainWindow(settings_org="ShortsAppTest", settings_app=name)


def test_v2_controls_exist(app):
    """Upload button, aspect/language/effects combos, music row,
    preview pane and reframe sliders are all present."""
    window = _window("TestV2Controls")
    assert window.upload_button is not None
    assert window.upload_button.text() == "Upload file"
    assert window.aspect_combo.count() == 3
    assert window.aspect_combo.currentData() == "vertical"
    assert [window.aspect_combo.itemData(i) for i in range(3)] == [
        "vertical", "square", "landscape"]
    langs = [window.language_combo.itemData(i)
             for i in range(window.language_combo.count())]
    assert langs[0] is None  # Auto
    assert "en" in langs and "bn" in langs
    assert window.language_combo.currentData() is None
    effects = [window.effects_combo.itemData(i)
               for i in range(window.effects_combo.count())]
    assert effects == ["none", "zoom_punch", "shake", "flash",
                       "blur_bg", "vignette", "grade", "grain",
                       "letterbox", "cinematic", "glow"]
    assert window.music_edit.text() == ""
    assert window.music_volume_spin.value() == 0.25
    assert window.preview is not None
    assert window.offset_slider.minimum() == -100
    assert window.offset_slider.maximum() == 100
    assert window.zoom_slider.minimum() == 100
    assert window.zoom_slider.maximum() == 200
    assert not window.reframe_button.isEnabled()
    window.close()


def test_v2_settings_roundtrip(app):
    """Aspect, language, effects and music survive a restart."""
    org, name = "ShortsAppTest", "TestV2Settings"
    first = _window(name)
    first.aspect_combo.setCurrentIndex(first.aspect_combo.findData("square"))
    first.language_combo.setCurrentIndex(
        first.language_combo.findData("bn"))
    first.effects_combo.setCurrentIndex(
        first.effects_combo.findData("vignette"))
    first.music_edit.setText("/tmp/song.mp3")
    first.music_volume_spin.setValue(0.5)
    first._save_settings()
    first.close()
    second = MainWindow(settings_org=org, settings_app=name)
    assert second.aspect_combo.currentData() == "square"
    assert second.language_combo.currentData() == "bn"
    assert second.effects_combo.currentData() == "vignette"
    assert second.music_edit.text() == "/tmp/song.mp3"
    assert second.music_volume_spin.value() == 0.5
    second.close()


def test_upload_button_sets_url_and_detects(app):
    """Upload picks a file, puts it in the URL field and Detects it."""
    window = _window("TestV2Upload")
    with mock.patch("src.gui.main_window.QFileDialog.getOpenFileName",
                    return_value=(DEMO, "")), \
         mock.patch.object(MainWindow, "_on_detect") as detect:
        window.upload_button.click()
    assert window.url_edit.text() == DEMO
    detect.assert_called_once()
    window.close()


def test_drop_accepts_video_only(app):
    """Drag-and-drop accepts video files and ignores other files."""
    if not os.path.isfile(DEMO):
        pytest.skip("demo clip not in repo (demo/ is not pushed)")
    window = _window("TestV2Drop")

    class _Mime:
        def __init__(self, urls):
            self._urls = urls

        def hasUrls(self):
            return bool(self._urls)

        def urls(self):
            return self._urls

    class _Event:
        def __init__(self, urls):
            self._mime = _Mime(urls)

        def mimeData(self):
            return self._mime

    assert MainWindow._dropped_video(
        _Event([QUrl.fromLocalFile(DEMO)])) == DEMO
    assert MainWindow._dropped_video(
        _Event([QUrl.fromLocalFile("/tmp/notes.txt")])) is None
    assert MainWindow._dropped_video(_Event([])) is None
    window.close()


def test_preview_plays_clip(app):
    """Selecting a finished VOD clip plays it in the preview pane
    and enables Re-render."""
    if not os.path.isfile(DEMO):
        pytest.skip("demo clip not in repo (demo/ is not pushed)")
    window = _window("TestV2Preview")
    window._clip_sources[DEMO] = {
        "source": DEMO, "start": 0.0, "end": 15.0, "reframe": True}
    window.outputs_list.addItem(DEMO)
    window.outputs_list.setCurrentRow(0)
    ok = _wait_for(lambda: window.preview._duration_ms > 0, timeout=15.0)
    assert ok, "preview never reported a duration"
    assert window.preview.path == DEMO
    ok = _wait_for(
        lambda: window.preview._player.position() > 500
        and window.preview._area._image is not None, timeout=15.0)
    assert ok, "preview never advanced or painted a frame"
    assert window.reframe_button.isEnabled()
    window.close()


def test_preview_fallback_bad_file(app, tmp_path):
    """A corrupt file falls back to the 'unavailable' notice and
    disables playback instead of crashing."""
    bad = tmp_path / "broken.mp4"
    bad.write_text("not a video")
    window = _window("TestV2PreviewBad")
    window.outputs_list.addItem(str(bad))
    window.outputs_list.setCurrentRow(0)
    ok = _wait_for(
        lambda: not window.preview._play_button.isEnabled(), timeout=15.0)
    assert ok, "preview never reported the bad file"
    assert "unavailable" in window.preview._strip_label.text().lower()
    assert not window.reframe_button.isEnabled()
    window.close()


def test_reframe_disabled_for_live_clip(app):
    """Live clips have no re-cuttable source: preview works,
    Re-render stays disabled."""
    window = _window("TestV2LiveReframe")
    window._clip_sources[DEMO] = {"reframe": False}
    window.outputs_list.addItem(DEMO)
    window.outputs_list.setCurrentRow(0)
    _wait_for(lambda: window.preview._duration_ms > 0, timeout=15.0)
    assert not window.reframe_button.isEnabled()
    window.close()


def test_reframe_starts_worker_with_offset_zoom(app, tmp_path):
    """Re-render cuts the same window again with the slider values
    and writes a '-reframed' file."""
    window = _window("TestV2Reframe")
    window.out_edit.setText(str(tmp_path))
    window._current_url = DEMO
    window._clip_sources[DEMO] = {
        "source": DEMO, "start": 2.0, "end": 7.0, "reframe": True}
    window.outputs_list.addItem(DEMO)
    window.outputs_list.setCurrentRow(0)
    window.offset_slider.setValue(25)
    window.zoom_slider.setValue(150)
    with mock.patch("src.gui.main_window.VodClipWorker") as fake_cls:
        window._on_reframe()
    assert fake_cls.call_count == 1
    args, kwargs = fake_cls.call_args
    assert args[0] == DEMO          # source
    assert args[1] == 2.0 and args[2] == 7.0
    assert args[3].endswith("-reframed.mp4")
    assert kwargs["framing_offset"] == pytest.approx(0.25)
    assert kwargs["framing_zoom"] == pytest.approx(1.5)
    window.close()


def test_music_browse_and_clear(app):
    """Music Browse fills the field; Clear empties it."""
    window = _window("TestV2Music")
    with mock.patch("src.gui.main_window.QFileDialog.getOpenFileName",
                    return_value=("/tmp/song.mp3", "")):
        window._on_browse_music()
    assert window.music_edit.text() == "/tmp/song.mp3"
    window._on_clear_music()
    assert window.music_edit.text() == ""
    window.close()
