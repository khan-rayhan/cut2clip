"""v1.0.6 scope: selectable duration, VOD batch cancel, ECC Minor
fixes, and the seven formerly-unwired modules from the 100-file zip
(audio_separation, batch_queue, hotkeys, keyframe_editor,
platform_presets, presets, thumbnail) fixed and wired in."""

import json
import os
import re
import subprocess
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _window(app, name):
    from PySide6.QtCore import QSettings

    from src.gui.main_window import MainWindow

    QSettings("ShortsAppTest", name).clear()
    return MainWindow(settings_org="ShortsAppTest", settings_app=name)


def _make_clip(path, seconds=3):
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error",
         "-f", "lavfi", "-i", f"testsrc=size=320x568:rate=10:duration={seconds}",
         "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
         "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
         "-c:a", "aac", str(path)],
        check=True, timeout=60)
    return str(path)


# ---------------------------------------------------------- duration

def test_clip_len_clamped_10_to_120_default_40():
    from src import highlights

    assert highlights.CLIP_LEN == 40.0
    assert highlights.clamp_clip_len(5) == 10.0
    assert highlights.clamp_clip_len(200) == 120.0
    assert highlights.clamp_clip_len(40) == 40.0
    assert highlights.clamp_clip_len("junk") == 40.0
    windows = highlights.select_windows([(100.0, 1.0)], 300.0, clip_len=15.0)
    assert windows[0].end - windows[0].start == 15.0
    windows = highlights.select_windows([(100.0, 1.0)], 300.0, clip_len=90.0)
    assert windows[0].end - windows[0].start == 90.0


def test_live_monitor_uses_chosen_duration(tmp_path):
    from src.live_monitor import LiveMonitor

    monitor = LiveMonitor("u", str(tmp_path), process=False, clip_len=60.0)
    monitor._on_spike(1000.0, 3.0, 10)
    start, end, _path = monitor._pending[0]
    assert end - start == 60.0
    assert start == 970.0  # centred on the spike
    # Ring buffer must retain enough for a 120s clip + settle time.
    long_monitor = LiveMonitor("u", str(tmp_path), process=False,
                               clip_len=120.0)
    assert long_monitor._keep_segments() * 10 >= 150


def test_duration_spin_settings_and_wiring(app):
    window = _window(app, "TestV106Duration")
    assert window.duration_spin.minimum() == 10
    assert window.duration_spin.maximum() == 120
    assert window.duration_spin.value() == 40
    window.duration_spin.setValue(25)
    window._save_settings()
    window.close()
    from src.gui.main_window import MainWindow

    again = MainWindow(settings_org="ShortsAppTest",
                       settings_app="TestV106Duration")
    assert again.duration_spin.value() == 25
    # Detect passes the chosen length to the clips worker.
    again._current_url = "https://example.invalid/v"
    with mock.patch("src.gui.main_window.ClipsWorker") as worker_cls:
        again._load_windows()
    assert worker_cls.call_args.kwargs["clip_len"] == 25.0
    again.close()


def test_clips_worker_passes_clip_len(app):
    from src.gui.workers import ClipsWorker
    from src.ingestion import VideoInfo

    info = VideoInfo(url="u", title="t", duration=300.0, is_live=False,
                     heatmap=[], auto_caption_urls={})
    worker = ClipsWorker("https://example.invalid/v", clip_len=15.0)
    with mock.patch("src.gui.workers.ingestion.probe", return_value=info), \
         mock.patch("src.gui.workers.ingestion.fetch_comment_points",
                    return_value=([], 0)), \
         mock.patch("src.gui.workers.highlights.heatmap_windows",
                    return_value=[]) as heat, \
         mock.patch("src.gui.workers.ingestion.audio_stream_source",
                    return_value=("https://example.invalid/a", {})), \
         mock.patch("src.gui.workers.highlights.combined_windows",
                    return_value=[]) as combined:
        worker.run()
    assert heat.call_args.kwargs["clip_len"] == 15.0
    assert combined.call_args.kwargs["clip_len"] == 15.0


# ---------------------------------------------------------- VOD cancel

def test_vod_worker_cancel_before_run(app, tmp_path):
    from src.gui.workers import VodClipWorker

    worker = VodClipWorker("https://example.invalid/v", 0, 40,
                           str(tmp_path / "out.mp4"))
    events = []
    worker.cancelled.connect(lambda: events.append("cancelled"))
    worker.finished_file.connect(lambda p: events.append("finished"))
    worker.failed.connect(lambda m: events.append("failed"))
    worker.cancel()
    worker.run()
    assert events == ["cancelled"]
    assert not (tmp_path / "out.mp4").exists()


def test_vod_worker_cancel_during_download(app, tmp_path):
    from src.gui.workers import VodClipWorker

    worker = VodClipWorker("https://example.invalid/v", 0, 40,
                           str(tmp_path / "out.mp4"))
    events = []
    worker.cancelled.connect(lambda: events.append("cancelled"))
    worker.failed.connect(lambda m: events.append(f"failed:{m}"))

    def fake_download(url, start, end, tmp, progress_cb=None):
        worker.cancel()
        progress_cb(0.5, "Downloading…")  # must raise the cancel

    with mock.patch("src.gui.workers.ingestion.download_section",
                    side_effect=fake_download):
        worker.run()
    assert events == ["cancelled"]


def test_batch_cancel_button_clears_pending(app):
    from src.highlights import ClipWindow

    window = _window(app, "TestV106Cancel")
    assert window.cancel_button is not None
    assert not window.cancel_button.isEnabled()
    window._pending = [ClipWindow(0, 40, 20, 0.9, "heatmap"),
                       ClipWindow(60, 100, 80, 0.8, "heatmap")]
    window._total_clips = 3
    window._done_clips = 0
    window._failed_clips = 0
    current = mock.Mock()
    window._current_vod_worker = current
    window.cancel_button.setEnabled(True)
    window._on_cancel_batch()
    current.cancel.assert_called_once()
    assert window._pending == []
    assert window._cancel_requested is True
    # The cancelled clip reports back: no warning dialog, batch ends.
    with mock.patch("src.gui.main_window.QMessageBox") as box_cls:
        window._on_clip_cancelled()
    box_cls.warning.assert_not_called()
    assert not window.cancel_button.isEnabled()
    assert window.process_button.isEnabled()
    assert "cancel" in window.statusBar().currentMessage().lower()
    window.close()


# ---------------------------------------------------------- ECC Minor

def test_transcript_url_scheme_and_size_checked():
    from src import highlights

    for bad in ("file:///etc/passwd", "http://example.invalid/c.json3",
                "ftp://example.invalid/c", ""):
        with pytest.raises(ValueError):
            highlights.fetch_transcript_events(bad)

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, size=-1):
            return b"x" * (highlights.MAX_TRANSCRIPT_BYTES + 1)

    with mock.patch("src.highlights.urllib.request.urlopen",
                    return_value=Resp()):
        with pytest.raises(ValueError):
            highlights.fetch_transcript_events(
                "https://example.invalid/big.json3")

    payload = json.dumps({"events": [
        {"tStartMs": 1000, "segs": [{"utf8": "hello"}]}]}).encode()

    class OkResp(Resp):
        def read(self, size=-1):
            return payload

    with mock.patch("src.highlights.urllib.request.urlopen",
                    return_value=OkResp()):
        assert highlights.fetch_transcript_events(
            "https://example.invalid/c.json3") == [(1.0, "hello")]


def test_dependency_caps():
    for name in ("requirements.txt", "pyproject.toml"):
        text = (ROOT / name).read_text(encoding="utf-8")
        for pkg in ("numpy", "streamlink", "chat-downloader",
                    "faster-whisper", "mediapipe",
                    "opencv-python-headless", "onnxruntime", "PySide6"):
            match = re.search(rf"{re.escape(pkg)}>=([0-9.]+),?(<[^\"',\s]+)?",
                              text)
            assert match is not None, (name, pkg)
            assert match.group(2), f"{name}: {pkg} has no upper cap"


def test_dead_background_artwork_removed():
    assert not (ROOT / "src" / "gui" / "background.jpg").exists()
    assert "background.jpg" not in (ROOT / "cut2clip.spec").read_text(
        encoding="utf-8")
    from src.gui import theme

    assert not hasattr(theme, "background_pixmap")
    assert not hasattr(theme, "background_blurred_pixmap")
    assert hasattr(theme, "logo_pixmap")


def test_slider_targets_and_accessible_names(app):
    from src.gui.theme import STYLE

    handle = re.search(r"QSlider::handle:horizontal \{([^}]*)\}", STYLE)
    assert handle is not None
    width = int(re.search(r"width: (\d+)px", handle.group(1)).group(1))
    height = int(re.search(r"height: (\d+)px", handle.group(1)).group(1))
    assert width >= 24 and height >= 24

    window = _window(app, "TestV106A11y")
    for attr in ("url_edit", "out_edit", "music_edit", "model_combo",
                 "performance_combo", "device_combo", "aspect_combo",
                 "language_combo", "effects_combo", "caption_combo",
                 "duration_spin", "offset_slider", "zoom_slider",
                 "windows_list", "outputs_list", "nav_list",
                 "vod_progress", "z_spin", "live_log", "live_clips",
                 "preset_combo", "cancel_button"):
        widget = getattr(window, attr)
        assert widget.accessibleName(), attr
    assert window.preview._seek.accessibleName()
    assert window.preview._play_button.accessibleName()
    window.close()


def test_ingestion_download_regression_guard(tmp_path):
    """The 100-file zip dropped downloads to 720p and set
    skip_download=True, breaking Pre-Recorded. Guard both."""
    from src import ingestion

    captured = {}

    def fake_extract(url, opts, download):
        captured.update(opts)
        captured["download"] = download
        Path(opts["outtmpl"]).write_bytes(b"x" * 100)
        return {}

    out = tmp_path / "section.mp4"
    with mock.patch.object(ingestion, "_extract", side_effect=fake_extract), \
         mock.patch.object(ingestion, "_media_duration", return_value=40.0):
        ingestion.download_section("https://example.invalid/v", 0, 40,
                                   str(out))
    assert "height<=1080" in captured["format"]
    assert "720" not in captured["format"]
    assert not captured.get("skip_download")
    assert captured["download"] is True


# ---------------------------------------------------------- 7 modules

def test_seven_modules_import(app):
    from src import (audio_separation, batch_queue, hotkeys,
                     keyframe_editor, platform_presets, presets, thumbnail)

    for module in (audio_separation, batch_queue, hotkeys,
                   keyframe_editor, platform_presets, presets, thumbnail):
        assert module is not None


def test_presets_roundtrip_and_traversal(tmp_path, monkeypatch):
    monkeypatch.setenv("CUT2CLIP_CONFIG_DIR", str(tmp_path))
    from src.presets import PresetManager

    names = [p["name"] for p in PresetManager.list_presets()]
    assert "youtube-shorts" in names  # defaults listed without files
    assert PresetManager.load_preset("youtube-shorts")["aspect"] == "vertical"
    assert PresetManager.save_preset(
        "my-preset", performance="lite", caption_style="neon",
        effects="glow", music=None, music_volume=0.3,
        music_has_voice=True, aspect="square", device="cpu",
        framing_offset=0.1, framing_zoom=1.2, clip_duration=25)
    loaded = PresetManager.load_preset("my-preset")
    assert loaded["caption_style"] == "neon"
    assert loaded["clip_duration"] == 25
    assert "my-preset" in [p["name"] for p in PresetManager.list_presets()]
    assert PresetManager.delete_preset("my-preset")
    assert not PresetManager.delete_preset("youtube-shorts")
    # Path traversal in a preset name must never escape the config dir.
    assert not PresetManager.save_preset(
        "../evil", performance="lite", caption_style="neon", effects="none",
        music=None, music_volume=0.25, music_has_voice=True,
        aspect="vertical", device="auto", framing_offset=0.0,
        framing_zoom=1.0)
    assert not (tmp_path.parent / "evil.json").exists()
    assert PresetManager.load_preset("../evil") is None


def test_platform_presets(tmp_path, monkeypatch):
    monkeypatch.setenv("CUT2CLIP_CONFIG_DIR", str(tmp_path))
    from src.platform_presets import (PlatformPresetManager,
                                      apply_platform_preset)

    spec = PlatformPresetManager.get_platform_spec("tiktok")
    assert spec["aspect"] == "vertical"
    params = apply_platform_preset("youtube-shorts", "in.mp4", "out.mp4")
    assert params["input_path"] == "in.mp4"
    assert params["output_path"] == "out.mp4"
    assert 10 <= params["clip_duration"] <= 120
    # Only keys process_clip / the GUI actually accept.
    assert "music_has_voice" not in params
    with pytest.raises(ValueError):
        PlatformPresetManager.get_platform_spec("myspace")


def test_batch_queue_processes_and_persists(tmp_path):
    from src.batch_queue import BatchQueue, ClipTask, QueueState

    done = []
    queue = BatchQueue(
        processor=lambda task: done.append(task.output_path) or task.output_path)
    queue.add_task(ClipTask("a.mp4", "a-out.mp4"))
    queue.add_task(ClipTask("b.mp4", "b-out.mp4"))
    assert queue.total_tasks == 2
    state_path = tmp_path / "queue.json"
    assert queue.save_state(str(state_path))
    loaded = BatchQueue.load_state(str(state_path))
    assert loaded.total_tasks == 2
    queue.run()
    assert done == ["a-out.mp4", "b-out.mp4"]
    assert queue.state == QueueState.FINISHED
    assert queue.completed_count == 2


def test_batch_queue_stop_and_errors():
    from src.batch_queue import BatchQueue, ClipTask

    results = []

    def processor(task):
        if task.input_path == "bad.mp4":
            raise RuntimeError("boom")
        return task.output_path

    queue = BatchQueue(
        processor=processor,
        on_clip_complete=lambda out, err: results.append((out, err)))
    queue.add_task(ClipTask("bad.mp4", "bad-out.mp4"))
    queue.add_task(ClipTask("ok.mp4", "ok-out.mp4"))
    queue.run()  # one failure must not stop the queue
    assert results[0][1] and "boom" in results[0][1]
    assert results[1] == ("ok-out.mp4", None)

    queue2 = BatchQueue(processor=processor)
    queue2.add_task(ClipTask("ok.mp4", "x.mp4"))
    queue2.stop()
    queue2.run()
    assert queue2.completed_count == 0


def test_hotkeys_toggle_logic():
    from src.hotkeys import HotkeyManager

    seen = []
    manager = HotkeyManager(on_toggle=seen.append, global_hotkey=False)
    manager.trigger()
    manager.trigger()
    assert seen == [True, False]
    manager.set_toggle_state(True)
    manager.trigger()
    assert seen[-1] is False
    manager.unregister()  # no-op without a global backend, never raises


def test_keyframe_editor_widget_and_presets(app, tmp_path, monkeypatch):
    monkeypatch.setenv("CUT2CLIP_CONFIG_DIR", str(tmp_path))
    from src.keyframe_editor import (KeyframePoint, KeyframePresetManager,
                                     TimelineWidget)

    widget = TimelineWidget(max_time=40.0)
    widget.add_keyframe(KeyframePoint(10.0, 0.2, 1.1))
    widget.add_keyframe(KeyframePoint(20.0, -0.1, 1.0))
    assert [k.time for k in widget.get_keyframes()] == [10.0, 20.0]
    widget.remove_keyframe(10.0)
    assert [k.time for k in widget.get_keyframes()] == [20.0]
    widget.set_max_time(25.0)
    assert widget.max_time == 25.0
    assert KeyframePresetManager.save_preset(
        "kf1", [KeyframePoint(5.0, 0.0, 1.0).to_dict()])
    assert KeyframePresetManager.load_preset("kf1")["keyframes"][0]["time"] == 5.0
    assert KeyframePresetManager.list_presets()[0]["name"] == "kf1"
    widget.close()


def test_thumbnail_and_audio_real_ffmpeg(tmp_path):
    clip = _make_clip(tmp_path / "clip.mp4")
    from src.audio_separation import AudioSeparator, extract_clip_audio
    from src.thumbnail import generate_thumbnail

    thumb = generate_thumbnail(clip, str(tmp_path))
    assert os.path.isfile(thumb) and os.path.getsize(thumb) > 0

    result = extract_clip_audio(clip, str(tmp_path))
    assert os.path.isfile(result["full"])
    assert os.path.isfile(result["voice"])
    assert os.path.isfile(result["music"])

    mixed = str(tmp_path / "mixed.m4a")
    AudioSeparator.mix_audio(result["voice"], result["music"], mixed)
    assert os.path.getsize(mixed) > 0
    replaced = str(tmp_path / "replaced.m4a")
    AudioSeparator.replace_voice(result["full"], result["voice"], replaced)
    assert os.path.getsize(replaced) > 0
    with pytest.raises(RuntimeError):
        generate_thumbnail(str(tmp_path / "missing.mp4"), str(tmp_path))


# ---------------------------------------------------------- wiring

def test_preset_combo_applies_to_controls(app, tmp_path, monkeypatch):
    monkeypatch.setenv("CUT2CLIP_CONFIG_DIR", str(tmp_path))
    window = _window(app, "TestV106Preset")
    index = window.preset_combo.findData("tiktok")
    assert index >= 0
    window.preset_combo.setCurrentIndex(index)
    window._on_apply_preset()
    assert window.aspect_combo.currentData() == "vertical"
    assert window.caption_combo.currentData() == "karaoke"
    assert 10 <= window.duration_spin.value() <= 120
    # Save current settings as a named preset, then it is listed.
    window.preset_name_edit.setText("my-look")
    window._on_save_preset()
    assert window.preset_combo.findData("preset:my-look") >= 0
    window.close()


def test_review_wiring_thumbnail_audio_keyframes(app):
    window = _window(app, "TestV106Review")
    assert window.thumbnail_button is not None
    assert window.extract_audio_button is not None
    assert window.keyframe_timeline is not None
    window._keyframes = [(5.0, 0.2, 1.1), (15.0, -0.1, 1.0)]
    window._update_keyframe_ui()
    assert [k.time for k in window.keyframe_timeline.get_keyframes()] == [5.0, 15.0]
    # Editing the timeline feeds back into the re-render keyframes.
    from src.keyframe_editor import KeyframePoint

    window.keyframe_timeline.add_keyframe(KeyframePoint(25.0, 0.0, 1.0))
    assert (25.0, 0.0, 1.0) in window._keyframes
    window.close()


def test_hotkey_shortcut_wired(app):
    window = _window(app, "TestV106Hotkey")
    assert window._hotkey_manager is not None
    assert window._hotkey_shortcut is not None
    # Toggling with no live stream detected must not crash or start.
    window._on_hotkey_toggle(True)
    window.close()
