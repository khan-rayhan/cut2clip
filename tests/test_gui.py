"""GUI tests, run offscreen (no display needed).

Workers are tested through their signals; the window is tested by
construction, settings round-trip, and the detect flow with a
mocked probe.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import sys
import time
import urllib.error
from types import ModuleType
from unittest import mock

import pytest
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from src.gui.main_window import MainWindow
from src.gui.workers import ClipsWorker, LiveWorker, ProbeWorker, VodClipWorker
from src.ingestion import HeatPoint, IngestionError, VideoInfo


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    yield application


def _wait_for(condition, timeout=15.0):
    """Pump Qt events until ``condition`` is true or the timeout hits."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        QApplication.processEvents()
        if condition():
            return True
        time.sleep(0.05)
    return condition()


def _run_worker(worker):
    """Start a QThread worker and wait until it finishes."""
    loop = QEventLoop()
    worker.finished.connect(loop.quit)
    QTimer.singleShot(20000, loop.quit)
    worker.start()
    loop.exec()
    worker.wait(2000)


def test_window_constructs(app):
    window = MainWindow(settings_org="ShortsAppTest", settings_app="Test1")
    assert window.url_edit is not None
    assert window.detect_button is not None
    assert window.windows_list is not None
    assert window.live_button is not None
    assert window.model_combo.count() == 3
    assert window.device_combo.count() == 3
    window.close()


def test_settings_roundtrip(app):
    org, name = "ShortsAppTest", "TestSettings"
    first = MainWindow(settings_org=org, settings_app=name)
    first.out_edit.setText("/tmp/test-clips")
    first.model_combo.setCurrentIndex(first.model_combo.findData("base"))
    first._save_settings()
    first.close()
    second = MainWindow(settings_org=org, settings_app=name)
    assert second.out_edit.text() == "/tmp/test-clips"
    assert second.model_combo.currentData() == "base"
    assert second.model_combo.currentText() == "Base"
    second.close()


def test_spike_threshold_level_label(app):
    """The level next to the spike threshold number follows the value:
    below 2.0 Low, 2.0–3.0 Medium, above 3.0 High."""
    from PySide6.QtCore import QSettings

    org, name = "ShortsAppTest", "TestZLevel"
    QSettings(org, name).clear()
    window = MainWindow(settings_org=org, settings_app=name)
    assert window.z_spin.value() == 2.5
    assert window.z_level_label.text() == "Medium"
    window.z_spin.setValue(1.5)
    assert window.z_level_label.text() == "Low"
    window.z_spin.setValue(4.0)
    assert window.z_level_label.text() == "High"
    window.close()


def test_probe_worker_invalid_url(app):
    received = {}
    worker = ProbeWorker("https://example.invalid/not-a-video")
    worker.finished_info.connect(lambda info: received.setdefault("info", info))
    worker.failed.connect(lambda msg: received.setdefault("error", msg))
    _run_worker(worker)
    assert "error" in received
    assert "info" not in received


def test_probe_worker_mocked(app):
    fake = VideoInfo(url="https://example.invalid/x", title="Fake Video",
                     duration=213.0, is_live=False, heatmap=[],
                     auto_caption_urls={})
    received = {}
    with mock.patch("src.ingestion.probe", return_value=fake):
        worker = ProbeWorker("https://example.invalid/x")
        worker.finished_info.connect(lambda info: received.setdefault("info", info))
        worker.failed.connect(lambda msg: received.setdefault("error", msg))
        _run_worker(worker)
    assert received.get("info") is fake
    assert "error" not in received


def test_vod_clip_worker_mocked(app, tmp_path):
    received = {}
    out_path = str(tmp_path / "clip.mp4")
    # Patch the names as the worker sees them: process_clip is
    # imported into the workers module, so patching src.pipeline
    # would not affect the worker's reference.
    with mock.patch("src.gui.workers.ingestion.download_section",
                    return_value="/tmp/fake.mp4") as dl, \
         mock.patch("src.gui.workers.process_clip",
                    return_value=out_path) as proc:
        worker = VodClipWorker("https://example.invalid/x", 20.0, 60.0,
                               out_path, model="tiny")
        worker.finished_file.connect(lambda p: received.setdefault("file", p))
        worker.failed.connect(lambda msg: received.setdefault("error", msg))
        _run_worker(worker)
    assert received.get("file") == out_path
    assert "error" not in received
    assert dl.called and proc.called


def test_live_worker_invalid_url(app, tmp_path):
    received = {}
    worker = LiveWorker("https://example.invalid/not-live", str(tmp_path))
    worker.failed.connect(lambda msg: received.setdefault("error", msg))
    worker.event.connect(lambda e: received.setdefault("event", e))
    _run_worker(worker)
    assert "error" in received


def test_window_detect_invalid_url(app):
    window = MainWindow(settings_org="ShortsAppTest", settings_app="Test2")
    window.url_edit.setText("https://example.invalid/not-a-video")
    window._on_detect()
    ok = _wait_for(lambda: "Could not detect" in window.info_label.text(),
                   timeout=20.0)
    assert ok, f"status stayed: {window.info_label.text()}"
    window.close()


def test_enter_in_url_field_starts_detect(app):
    """Enter in the URL field triggers Detect (from the pasted
    minimal-UI demo). The handler is mocked so no probe starts."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    window = MainWindow(settings_org="ShortsAppTest", settings_app="TestEnter")
    window.url_edit.setText("https://example.invalid/not-a-video")
    with mock.patch.object(window, "_on_detect") as detect:
        QTest.keyClick(window.url_edit, Qt.Key.Key_Return)
        assert detect.call_count == 1
    window.close()


def test_detect_ignores_reentry_while_running(app):
    """A second _on_detect while the probe runs (button disabled)
    must not start another ProbeWorker."""
    window = MainWindow(settings_org="ShortsAppTest", settings_app="TestReentry")
    window.url_edit.setText("https://example.invalid/not-a-video")
    window._on_detect()
    assert not window.detect_button.isEnabled()
    # Only ProbeWorkers count here: the DeviceDetectWorker also
    # lives in _workers while its first detection runs.
    probes = lambda: [w for w in window._workers
                      if isinstance(w, ProbeWorker)]
    assert len(probes()) == 1
    window._on_detect()  # re-entry: Enter pressed or file dropped mid-probe
    assert len(probes()) == 1
    ok = _wait_for(lambda: "Could not detect" in window.info_label.text(),
                   timeout=20.0)
    assert ok, f"status stayed: {window.info_label.text()}"
    assert window.detect_button.isEnabled()
    window.close()


def test_caption_combo_and_roundtrip(app):
    from PySide6.QtCore import QSettings

    org, name = "ShortsAppTest", "TestCaptionStyle"
    QSettings(org, name).clear()  # a previous run saved "neon" here
    first = MainWindow(settings_org=org, settings_app=name)
    assert first.caption_combo.count() == 10
    assert [first.caption_combo.itemText(i)
            for i in range(first.caption_combo.count())] == [
        "Hormozi", "MrBeast bold", "TikTok", "Karaoke highlight",
        "Neon glow", "Minimal clean", "Bangla bold", "Outline pop",
        "Gradient", "Custom"]
    assert first.caption_combo.currentData() == "hormozi"
    assert first.caption_combo.currentText() == "Hormozi"
    first.caption_combo.setCurrentIndex(first.caption_combo.findData("neon"))
    first._save_settings()
    first.close()
    second = MainWindow(settings_org=org, settings_app=name)
    assert second.caption_combo.currentData() == "neon"
    assert second.caption_combo.currentText() == "Neon glow"
    second.close()


def test_auto_top3_processes_first_three_windows(app, tmp_path):
    """Auto-clip top 3 queues exactly the first three windows,
    ignoring the checkboxes, and finishes them all."""
    from PySide6.QtCore import QThread, Signal

    from src.highlights import ClipWindow

    class FakeWorker(QThread):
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
            FakeWorker.created.append(caption_style)

        def run(self):
            self.finished_file.emit(self.out_path)

    window = MainWindow(settings_org="ShortsAppTest", settings_app="TestAuto3")
    window.out_edit.setText(str(tmp_path))
    window._current_url = "https://example.invalid/x"
    window.caption_combo.setCurrentIndex(
        window.caption_combo.findData("tiktok"))
    windows = [ClipWindow(start=float(10 + 40 * i), end=float(50 + 40 * i),
                          peak_time=float(30 + 40 * i), score=0.9 - 0.1 * i,
                          source="heatmap") for i in range(5)]
    window._on_windows(windows)
    assert window.auto_button.isEnabled()
    with mock.patch("src.gui.main_window.VodClipWorker", FakeWorker):
        window._on_auto_top3()
        ok = _wait_for(lambda: window.outputs_list.count() == 3, timeout=10.0)
    assert ok, f"outputs: {window.outputs_list.count()}"
    assert window.auto_button.isEnabled()  # re-enabled when done
    # The caption style picked in settings reached every worker.
    assert FakeWorker.created == ["tiktok"] * 3
    # Only the first three windows were processed, in order.
    stamps = [window.outputs_list.item(i).text() for i in range(3)]
    assert stamps[0].endswith("clip-00-10.mp4")
    assert stamps[1].endswith("clip-00-50.mp4")
    assert stamps[2].endswith("clip-01-30.mp4")
    window.close()


def test_clips_worker_falls_back_when_comments_fail(app):
    """Comments disabled/unavailable must not break detection:
    the worker falls back to the heatmap alone."""
    fake = VideoInfo(url="https://example.invalid/x", title="Fake Video",
                     duration=180.0, is_live=False,
                     heatmap=[HeatPoint(58, 60, 1.0),
                              HeatPoint(60, 62, 0.9),
                              HeatPoint(138, 140, 0.8)],
                     auto_caption_urls={})
    received = {}
    with mock.patch("src.ingestion.probe", return_value=fake), \
         mock.patch("src.ingestion.fetch_comments",
                    side_effect=IngestionError("comments disabled")):
        worker = ClipsWorker("https://example.invalid/x")
        worker.finished_windows.connect(
            lambda w: received.setdefault("windows", w))
        worker.failed.connect(lambda msg: received.setdefault("error", msg))
        _run_worker(worker)
    assert "error" not in received
    assert received["windows"]
    assert all(w.source == "heatmap" for w in received["windows"])


def test_clips_worker_uses_audio_transcript_fallback_without_heatmap(app):
    from src.highlights import ClipWindow

    fake = VideoInfo(url="https://example.invalid/x", title="No Heatmap",
                     duration=180.0, is_live=False, heatmap=[],
                     auto_caption_urls={"en": "https://example.invalid/captions.json3"})
    expected = [ClipWindow(start=20.0, end=60.0, peak_time=40.0,
                           score=0.9, source="audio+transcript")]
    received = {}
    with mock.patch("src.ingestion.probe", return_value=fake), \
         mock.patch("src.ingestion.fetch_comment_points", return_value=(None, 0)), \
         mock.patch("src.ingestion.audio_stream_source",
                    return_value=("https://example.invalid/audio", {"User-Agent": "test"})), \
         mock.patch("src.gui.workers.highlights.combined_windows",
                    return_value=expected) as fallback:
        worker = ClipsWorker(fake.url)
        worker.finished_windows.connect(lambda windows: received.setdefault("windows", windows))
        worker.failed.connect(lambda message: received.setdefault("error", message))
        _run_worker(worker)
    assert received.get("windows") == expected
    assert "error" not in received
    fallback.assert_called_once_with(
        "https://example.invalid/audio", fake.auto_caption_urls["en"],
        180.0, top_n=5, clip_len=40.0,
            audio_headers={"User-Agent": "test"})


def test_existing_clip_output_is_not_overwritten(tmp_path):
    from src.gui.main_window import _unused_output_path

    original = tmp_path / "clip-00-20.mp4"
    original.write_bytes(b"previous export")
    second = _unused_output_path(str(original))
    assert second.endswith("clip-00-20-2.mp4")
    assert original.read_bytes() == b"previous export"


# ------------------------------------------------------- save location + updates


def test_save_to_button_updates_output_folder(app, tmp_path):
    window = MainWindow(settings_org="ShortsAppTest", settings_app="TestSaveTo")
    assert window.save_to_button is not None
    assert window.save_to_button.text() == "Save to…"
    target = str(tmp_path / "clips")
    with mock.patch("src.gui.main_window.QFileDialog.getExistingDirectory",
                    return_value=target):
        window._on_save_to()
    assert window.out_edit.text() == target
    assert "Clips will be saved to" in window.statusBar().currentMessage()
    window.close()


def test_save_to_cancel_changes_nothing(app):
    window = MainWindow(settings_org="ShortsAppTest", settings_app="TestSaveTo2")
    before = window.out_edit.text()
    with mock.patch("src.gui.main_window.QFileDialog.getExistingDirectory",
                    return_value=""):
        window._on_save_to()
    assert window.out_edit.text() == before
    window.close()


def test_update_controls_exist(app):
    from src import __version__, updates

    window = MainWindow(settings_org="ShortsAppTest", settings_app="TestUpdates")
    assert "yt-dlp:" in window.ytdlp_label.text()
    assert updates.installed_ytdlp_version() in window.ytdlp_label.text()
    assert window.ytdlp_check_button is not None
    assert window.ytdlp_update_button is not None
    assert not window.ytdlp_update_button.isEnabled()
    assert window.app_check_button is not None
    assert __version__ in window.app_version_label.text()
    window.close()


def test_ytdlp_check_result_newer_offers_update(app):
    window = MainWindow(settings_org="ShortsAppTest", settings_app="TestYtNew")
    with mock.patch("src.gui.main_window.QMessageBox"):
        window._on_ytdlp_check_result(
            {"installed": "2026.11.23", "latest": "2026.11.24"})
    assert window.ytdlp_update_button.isEnabled()
    assert "2026.11.24" in window.statusBar().currentMessage()
    window.close()


def test_ytdlp_check_result_up_to_date(app):
    window = MainWindow(settings_org="ShortsAppTest", settings_app="TestYtOk")
    window._on_ytdlp_check_result(
        {"installed": "2026.11.23", "latest": "2026.11.23"})
    assert not window.ytdlp_update_button.isEnabled()
    assert "up to date" in window.statusBar().currentMessage()
    window.close()


def test_ytdlp_check_result_no_network(app):
    window = MainWindow(settings_org="ShortsAppTest", settings_app="TestYtNet")
    window._on_ytdlp_check_result(
        {"installed": "2026.11.23", "latest": None})
    assert "Could not reach PyPI" in window.statusBar().currentMessage()
    window.close()


def test_app_check_result_available(app):
    window = MainWindow(settings_org="ShortsAppTest", settings_app="TestAppNew")
    with mock.patch("src.gui.main_window.QMessageBox"):
        window._on_app_check_result(
            {"available": True, "version": "1.0.7", "tag": "v1.0.7",
             "notes": "New stuff.", "assets": {}})
    assert "1.0.7" in window.app_version_label.text()
    assert "available" in window.statusBar().currentMessage()
    window.close()


def test_app_check_result_up_to_date(app):
    """Manual check, up to date: status line AND a dialog, so the
    answer cannot be missed."""
    window = MainWindow(settings_org="ShortsAppTest", settings_app="TestAppOk")
    with mock.patch("src.gui.main_window.QMessageBox") as box_cls:
        window._on_app_check_result(
            {"available": False, "version": "1.0.6", "tag": "v1.0.6",
             "notes": "", "assets": {}})
    assert "up to date" in window.statusBar().currentMessage()
    box_cls.information.assert_called_once()
    assert "up to date" in box_cls.information.call_args.args[1]
    window.close()


def test_app_check_result_error(app):
    """Manual check, network error: status line AND a warning
    dialog."""
    window = MainWindow(settings_org="ShortsAppTest", settings_app="TestAppErr")
    with mock.patch("src.gui.main_window.QMessageBox") as box_cls:
        window._on_app_check_result({"error": "boom"})
    assert "Could not check" in window.statusBar().currentMessage()
    box_cls.warning.assert_called_once()
    assert "Could not check" in box_cls.warning.call_args.args[1]
    window.close()


def test_app_check_result_silent_stays_silent(app):
    """The silent launch check never dialogs on up-to-date or
    network error — only a newer release pops."""
    window = MainWindow(settings_org="ShortsAppTest",
                        settings_app="TestAppSilent")
    with mock.patch("src.gui.main_window.QMessageBox") as box_cls:
        window._on_app_check_result(
            {"available": False, "version": "1.0.6", "tag": "v1.0.6",
             "notes": "", "assets": {}}, silent=True)
        window._on_app_check_result({"error": "boom"}, silent=True)
    box_cls.assert_not_called()
    box_cls.information.assert_not_called()
    box_cls.warning.assert_not_called()
    window.close()


def test_ytdlp_silent_check_frozen_pops_direct_update(app):
    """Direct yt-dlp update: in the frozen/installed app the
    silent launch check DOES pop when a newer yt-dlp exists —
    it can now update itself from PyPI without waiting for a
    Cut2Clip release. "Later" is still remembered per version."""
    from PySide6.QtCore import QSettings

    QSettings("ShortsAppTest", "TestYtFrozenSilent").clear()
    window = MainWindow(settings_org="ShortsAppTest",
                        settings_app="TestYtFrozenSilent")
    result = {"installed": "2026.11.23", "latest": "2026.12.12"}
    with mock.patch("src.updates.is_frozen", return_value=True), \
         mock.patch("src.gui.main_window.QMessageBox") as box_cls:
        box = box_cls.return_value
        update_btn, later_btn = mock.Mock(), mock.Mock()
        box.addButton.side_effect = [update_btn, later_btn]
        box.clickedButton.return_value = later_btn
        window._on_ytdlp_check_result(result, silent=True)
        box_cls.assert_called_once()
        assert window.ytdlp_update_button.isEnabled()
        assert "2026.12.12" in window.statusBar().currentMessage()
        # Dismissed version does not pop again on launch.
        box_cls.reset_mock()
        window._on_ytdlp_check_result(result, silent=True)
        box_cls.assert_not_called()
    window.close()


def test_ytdlp_dismissal_remembered_per_version(app):
    """Source run: "Later" is remembered for that yt-dlp version
    in QSettings, so the silent check does not pop it again; a
    newer version pops again, and a manual check always pops."""
    from PySide6.QtCore import QSettings

    QSettings("ShortsAppTest", "TestYtDismiss").clear()
    window = MainWindow(settings_org="ShortsAppTest",
                        settings_app="TestYtDismiss")
    with mock.patch("src.updates.is_frozen", return_value=False), \
         mock.patch("src.gui.main_window.QMessageBox") as box_cls:
        box = box_cls.return_value
        update_btn, later_btn = mock.Mock(), mock.Mock()
        box.addButton.side_effect = [update_btn, later_btn]
        box.clickedButton.return_value = later_btn
        # First silent check pops; user picks Later.
        window._on_ytdlp_check_result(
            {"installed": "2026.11.23", "latest": "2026.12.12"},
            silent=True)
        box_cls.assert_called_once()
        assert window._ytdlp_dismissed_version() == "2026.12.12"
        # Same version, next launch: no popup.
        box_cls.reset_mock()
        window._on_ytdlp_check_result(
            {"installed": "2026.11.23", "latest": "2026.12.12"},
            silent=True)
        box_cls.assert_not_called()
        assert window.ytdlp_update_button.isEnabled()
        # A manual check for the dismissed version still pops.
        box.addButton.side_effect = [update_btn, later_btn]
        window._on_ytdlp_check_result(
            {"installed": "2026.11.23", "latest": "2026.12.12"},
            silent=False)
        box_cls.assert_called_once()
        # A newer yt-dlp than the dismissed one pops silently.
        box_cls.reset_mock()
        box.addButton.side_effect = [update_btn, later_btn]
        window._on_ytdlp_check_result(
            {"installed": "2026.11.23", "latest": "2027.01.01"},
            silent=True)
        box_cls.assert_called_once()
    window.close()


def test_ytdlp_update_frozen_starts_direct_update(app):
    """Frozen app: Update starts the direct yt-dlp update worker
    instead of the old "wait for the next Cut2Clip release"
    dialog."""
    window = MainWindow(settings_org="ShortsAppTest", settings_app="TestFrozen")
    with mock.patch("src.updates.is_frozen", return_value=True), \
         mock.patch("src.gui.main_window.QMessageBox") as box_cls, \
         mock.patch("src.gui.main_window.YtDlpUpdateWorker") as worker_cls:
        window._on_ytdlp_update()
        worker_cls.assert_called_once()
        worker_cls.return_value.start.assert_called_once()
        box_cls.assert_not_called()
        assert not window.ytdlp_update_button.isEnabled()
    window.close()


# ------------------------------------------------------------ Device & GPU

from src import device_info
from src.device_info import DeviceInfo

_GPU_INFO = DeviceInfo(
    cpu_name="Intel Core i7-12700H", cpu_cores=14,
    gpus=[{"name": "NVIDIA GeForce RTX 4060", "memory_mb": 8192}],
    cuda_available=True, cuda_version="12.4",
    onnx_providers=["CUDAExecutionProvider", "CPUExecutionProvider"])

_NO_GPU_INFO = DeviceInfo(
    cpu_name="Intel Core i5-8250U", cpu_cores=4,
    gpus=[], cuda_available=False, cuda_version=None,
    onnx_providers=["CPUExecutionProvider"])


def _make_ctranslate2(count):
    """A fake ctranslate2 reporting *count* CUDA devices."""
    mod = ModuleType("ctranslate2")
    mod.get_cuda_device_count = lambda: count
    return mod


def _device_window(app, name, info, clear_settings=True):
    """A MainWindow whose detection is mocked to *info*.

    Detection is cached module-wide, so the cache is cleared first:
    otherwise a real (or earlier mocked) result would leak in.
    Settings are cleared too (unless *clear_settings* is False):
    closeEvent saves the Device combo, so a previous run's choice
    would otherwise leak into this one. Detection runs on a
    worker thread, so this waits until the labels fill in;
    ctranslate2 is mocked to match the mocked hardware (a GPU
    means a usable CUDA device), since resolve_device() verifies
    CUDA through it."""
    from PySide6.QtCore import QSettings

    if clear_settings:
        QSettings("ShortsAppTest", name).clear()
    device_info._CACHED = None
    patcher = mock.patch.object(device_info, "detect",
                                return_value=info)
    patcher.start()
    ct_patcher = mock.patch.dict(
        sys.modules,
        {"ctranslate2": _make_ctranslate2(1 if info.gpus else 0)})
    ct_patcher.start()
    window = MainWindow(settings_org="ShortsAppTest", settings_app=name)
    window._device_patcher = patcher
    window._ct_patcher = ct_patcher
    # Detection runs on a worker thread: wait until the labels
    # fill in AND the worker has fully finished (the Refresh
    # button is re-enabled on finished), so a click on Refresh
    # right after this cannot be swallowed by a disabled button.
    assert _wait_for(
        lambda: window.device_cuda_label.text() not in (
            "", "CUDA: Detecting…")
        and window.device_refresh_button.isEnabled(),
        timeout=10), "device labels never filled in"
    return window


def _close_device_window(window):
    window._device_patcher.stop()
    window._ct_patcher.stop()
    device_info._CACHED = None
    window.close()


def _set_device(window, value):
    window.device_combo.setCurrentIndex(
        window.device_combo.findData(value))


def test_device_gpu_group_exists(app):
    """The Device & GPU group shows the detected hardware, the
    active backend, and a hidden warning on the Settings tab."""
    window = _device_window(app, "TestDeviceGroup", _GPU_INFO)
    assert window.device_panel is not None
    assert window.device_cpu_label.text() == (
        "CPU: Intel Core i7-12700H (14 cores)")
    assert window.device_gpu_label.text() == (
        "GPU: NVIDIA GeForce RTX 4060 (8.0 GB)")
    assert window.device_cuda_label.text() == "CUDA: Available 12.4"
    assert window.device_active_label.text() == "Active backend: Not run yet"
    assert window.device_refresh_button.text() == "Refresh"
    # No warning: a GPU is present and Auto never warns.
    assert window.device_warning_label.isHidden()
    _close_device_window(window)


def test_device_gpu_group_no_gpu(app):
    window = _device_window(app, "TestDeviceNoGpu", _NO_GPU_INFO)
    assert window.device_cpu_label.text() == (
        "CPU: Intel Core i5-8250U (4 cores)")
    assert window.device_gpu_label.text() == "GPU: No GPU detected"
    assert window.device_cuda_label.text() == "CUDA: Not available"
    _close_device_window(window)


def test_device_refresh_button_reruns_detection(app):
    """Refresh re-runs detection and the labels show the new result."""
    window = _device_window(app, "TestDeviceRefresh", _GPU_INFO)
    assert "RTX 4060" in window.device_gpu_label.text()
    newer = DeviceInfo(
        cpu_name="Intel Core i7-12700H", cpu_cores=14,
        gpus=[{"name": "NVIDIA GeForce RTX 5070", "memory_mb": 12288}],
        cuda_available=True, cuda_version="12.8",
        onnx_providers=["CUDAExecutionProvider", "CPUExecutionProvider"])
    window._device_patcher.stop()
    device_info._CACHED = None
    patcher = mock.patch.object(device_info, "detect", return_value=newer)
    patcher.start()
    window._device_patcher = patcher
    window.device_refresh_button.click()
    # Refresh re-detects on a worker thread: wait for the new result.
    assert _wait_for(
        lambda: "RTX 5070" in window.device_gpu_label.text(),
        timeout=10)
    assert window.device_gpu_label.text() == (
        "GPU: NVIDIA GeForce RTX 5070 (12.0 GB)")
    assert window.device_cuda_label.text() == "CUDA: Available 12.8"
    _close_device_window(window)


def test_device_warning_shown_for_cuda_without_gpu(app):
    """CUDA picked with no GPU: the fallback warning appears."""
    window = _device_window(app, "TestDeviceWarn", _NO_GPU_INFO)
    assert window.device_warning_label.isHidden()
    _set_device(window, "cuda")
    assert not window.device_warning_label.isHidden()
    assert "falling back" in window.device_warning_label.text()
    _close_device_window(window)


def test_device_warning_hidden_on_auto_and_cpu(app):
    """Auto and CPU never warn, even with no GPU present."""
    window = _device_window(app, "TestDeviceWarnOk", _NO_GPU_INFO)
    _set_device(window, "cuda")
    assert not window.device_warning_label.isHidden()
    _set_device(window, "auto")
    assert window.device_warning_label.isHidden()
    _set_device(window, "cpu")
    assert window.device_warning_label.isHidden()
    _close_device_window(window)


def test_device_warning_hidden_when_gpu_present(app):
    """CUDA picked with a GPU present: no warning."""
    window = _device_window(app, "TestDeviceWarnGpu", _GPU_INFO)
    _set_device(window, "cuda")
    assert window.device_warning_label.isHidden()
    _close_device_window(window)


def test_device_warning_updates_on_refresh(app):
    """Refresh re-evaluates the warning: a GPU appearing clears it."""
    window = _device_window(app, "TestDeviceWarnRefresh", _NO_GPU_INFO)
    _set_device(window, "cuda")
    assert not window.device_warning_label.isHidden()
    window._device_patcher.stop()
    device_info._CACHED = None
    patcher = mock.patch.object(device_info, "detect",
                                return_value=_GPU_INFO)
    patcher.start()
    window._device_patcher = patcher
    # A GPU appearing means ctranslate2 can see CUDA too: swap
    # that mock as well, or resolve_device() still falls back.
    window._ct_patcher.stop()
    ct_patcher = mock.patch.dict(
        sys.modules, {"ctranslate2": _make_ctranslate2(1)})
    ct_patcher.start()
    window._ct_patcher = ct_patcher
    window.device_refresh_button.click()
    assert _wait_for(lambda: window.device_warning_label.isHidden(),
                     timeout=10)
    assert "RTX 4060" in window.device_gpu_label.text()
    _close_device_window(window)


def test_device_warning_shown_when_ctranslate2_reports_no_cuda(app):
    """GPU present, but ctranslate2 reports no CUDA device: the
    warning must show even though a GPU was found."""
    from PySide6.QtCore import QSettings

    QSettings("ShortsAppTest", "TestDeviceWarnCt2").clear()
    device_info._CACHED = None
    patcher = mock.patch.object(device_info, "detect",
                                return_value=_GPU_INFO)
    patcher.start()
    ct_patcher = mock.patch.dict(
        sys.modules, {"ctranslate2": _make_ctranslate2(0)})
    ct_patcher.start()
    window = MainWindow(settings_org="ShortsAppTest",
                        settings_app="TestDeviceWarnCt2")
    try:
        assert _wait_for(
            lambda: window.device_cuda_label.text() not in (
                "", "CUDA: Detecting…"),
            timeout=10)
        _set_device(window, "cuda")
        assert not window.device_warning_label.isHidden()
        assert "ctranslate2" in window.device_warning_label.text()
    finally:
        patcher.stop()
        ct_patcher.stop()
        device_info._CACHED = None
        window.close()


def test_device_cuda_label_gpu_without_version(app):
    """GPU found via nvidia-smi with no CUDA version: the label
    must not claim CUDA is "Available"."""
    info = DeviceInfo(
        cpu_name="Intel Core i7-12700H", cpu_cores=14,
        gpus=[{"name": "NVIDIA GeForce RTX 4060", "memory_mb": 8192}],
        cuda_available=True, cuda_version=None,
        onnx_providers=["CPUExecutionProvider"])
    window = _device_window(app, "TestDeviceNoVersion", info)
    assert window.device_cuda_label.text() == (
        "CUDA: GPU found, CUDA version unknown")
    _close_device_window(window)


def test_window_constructs_without_blocking_on_slow_detection(app):
    """Detection runs off the GUI thread: constructing the window
    returns promptly even when detect() takes 3 s, and the
    labels fill in when detection finishes."""
    from PySide6.QtCore import QSettings

    QSettings("ShortsAppTest", "TestSlowDetect").clear()
    device_info._CACHED = None

    def slow_detect():
        time.sleep(3.0)
        return _GPU_INFO

    patcher = mock.patch.object(device_info, "detect",
                                side_effect=slow_detect)
    patcher.start()
    ct_patcher = mock.patch.dict(
        sys.modules, {"ctranslate2": _make_ctranslate2(1)})
    ct_patcher.start()
    window = None
    try:
        started = time.monotonic()
        window = MainWindow(settings_org="ShortsAppTest",
                            settings_app="TestSlowDetect")
        elapsed = time.monotonic() - started
        assert elapsed < 2.0, (
            f"window construction blocked {elapsed:.2f}s on detection")
        # Detection still running: placeholders, not stale values.
        assert window.device_cuda_label.text() == "CUDA: Detecting…"
        assert window.device_refresh_button.isEnabled() is False
        assert _wait_for(
            lambda: window.device_cuda_label.text()
            == "CUDA: Available 12.4",
            timeout=10)
        assert window.device_gpu_label.text() == (
            "GPU: NVIDIA GeForce RTX 4060 (8.0 GB)")
        # The Refresh button is re-enabled when the worker thread
        # itself finishes, just after the labels fill in.
        assert _wait_for(
            lambda: window.device_refresh_button.isEnabled(),
            timeout=10)
    finally:
        patcher.stop()
        ct_patcher.stop()
        device_info._CACHED = None
        if window is not None:
            window.close()


def test_close_waits_for_slow_device_detection(app):
    """Regression (v1.0.5 smoke-test crash): closing the window
    while detection is still running must wait for the
    DeviceDetectWorker instead of destroying a running QThread
    — that abort killed the frozen exe, which exits right after
    building the window, and can hit a user who closes the app
    just after launch too."""
    from PySide6.QtCore import QSettings

    QSettings("ShortsAppTest", "TestCloseSlowDetect").clear()
    device_info._CACHED = None

    def slow_detect():
        time.sleep(3.0)
        return _GPU_INFO

    patcher = mock.patch.object(device_info, "detect",
                                side_effect=slow_detect)
    patcher.start()
    ct_patcher = mock.patch.dict(
        sys.modules, {"ctranslate2": _make_ctranslate2(1)})
    ct_patcher.start()
    window = None
    try:
        window = MainWindow(settings_org="ShortsAppTest",
                            settings_app="TestCloseSlowDetect")
        assert window._device_worker is not None
        assert window._device_worker.isRunning()
        started = time.monotonic()
        window.close()
        elapsed = time.monotonic() - started
        # closeEvent waited for the 3 s detection instead of
        # returning at once with the thread still running.
        assert elapsed > 1.0, (
            f"close returned after {elapsed:.2f}s with detection running")
        assert elapsed < 15.0
        assert not window._device_worker.isRunning()
        assert window._wait_for_device_worker() is True
    finally:
        patcher.stop()
        ct_patcher.stop()
        device_info._CACHED = None


def test_smoke_test_exits_cleanly(app):
    """Regression (v1.0.5 smoke-test crash): the exact path the
    CI smoke step runs — build the window offscreen and exit —
    must exit 0. Before the device-worker wait it aborted with
    "QThread: Destroyed while thread is still running" (exit
    134 here; 0xC0000409 in the frozen Windows exe)."""
    import subprocess

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    result = subprocess.run(
        [sys.executable, "-m", "src.gui_main", "--smoke-test"],
        cwd=root, env=env, capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, (
        f"smoke test exited {result.returncode}: "
        f"{result.stdout[-500:]} {result.stderr[-500:]}")
    assert "Smoke test OK" in result.stdout


def test_active_backend_updates_after_clip_done(app):
    """After a clip finishes, the line shows what transcription
    really ran on (mocked here), not just the Device setting."""
    window = _device_window(app, "TestDeviceClipDone", _GPU_INFO)
    _set_device(window, "cpu")
    # _on_clip_done is a mid-run callback: _start_processing normally
    # sets these counters before any worker can finish a clip.
    window._done_clips = 0
    window._failed_clips = 0
    window._total_clips = 1
    with mock.patch("src.captions.last_resolved_device",
                    return_value={"device": "cuda",
                                  "compute_type": "float16"}):
        window._on_clip_done("/tmp/fake-clip.mp4")
    assert window.device_active_label.text() == (
        "Active backend: CUDA — NVIDIA GeForce RTX 4060")
    with mock.patch("src.captions.last_resolved_device",
                    return_value={"device": "cpu",
                                  "compute_type": "int8"}):
        window._on_clip_done("/tmp/fake-clip-2.mp4")
    assert window.device_active_label.text() == (
        "Active backend: CPU — no GPU in use")
    _close_device_window(window)


def test_active_backend_updates_after_clip_failed(app):
    """A clip that fails after transcription still updates the
    backend line from what transcription resolved to."""
    window = _device_window(app, "TestDeviceClipFailed", _GPU_INFO)
    _set_device(window, "cpu")
    window._done_clips = 0
    window._failed_clips = 0
    window._total_clips = 1
    with mock.patch("src.captions.last_resolved_device",
                    return_value={"device": "cuda",
                                  "compute_type": "float16"}), \
            mock.patch("src.gui.main_window.QMessageBox.warning"):
        window._on_clip_failed("boom")
    assert window.device_active_label.text() == (
        "Active backend: CUDA — NVIDIA GeForce RTX 4060")
    _close_device_window(window)


def test_active_backend_updates_after_live_clip(app):
    """The live "clip" event updates the backend line the same way."""
    window = _device_window(app, "TestDeviceLiveClip", _GPU_INFO)
    with mock.patch("src.captions.last_resolved_device",
                    return_value={"device": "cuda",
                                  "compute_type": "float16"}):
        window._on_live_event({"type": "clip",
                               "path": "/tmp/live-clip.mp4"})
    assert window.device_active_label.text() == (
        "Active backend: CUDA — NVIDIA GeForce RTX 4060")
    _close_device_window(window)


def test_active_backend_after_detect_ignores_stale_run(app):
    """After Detect, the line resolves the current Device setting —
    a stale record from an earlier run is never shown."""
    window = _device_window(app, "TestDeviceDetect", _GPU_INFO)
    with mock.patch("src.captions.last_resolved_device",
                    return_value={"device": "cuda",
                                  "compute_type": "float16"}):
        # Stale CUDA record, but the setting is CPU: CPU wins.
        _set_device(window, "cpu")
        window._on_windows([])
        assert window.device_active_label.text() == (
            "Active backend: CPU — no GPU in use")
        # And with CUDA picked and a GPU present, CUDA shows.
        _set_device(window, "cuda")
        window._on_windows([])
        assert window.device_active_label.text() == (
            "Active backend: CUDA — NVIDIA GeForce RTX 4060")
    _close_device_window(window)


def test_device_combo_untouched(app):
    """The Device combo itself is unchanged: 3 items, and the
    choice round-trips through settings."""
    window = _device_window(app, "TestDeviceCombo", _GPU_INFO)
    assert window.device_combo.count() == 3
    assert [window.device_combo.itemData(i) for i in range(3)] == [
        "auto", "cpu", "cuda"]
    assert [window.device_combo.itemText(i) for i in range(3)] == [
        "Auto", "CPU", "CUDA"]
    _set_device(window, "cuda")
    window._save_settings()
    _close_device_window(window)
    second = _device_window(app, "TestDeviceCombo", _GPU_INFO,
                            clear_settings=False)
    assert second.device_combo.currentData() == "cuda"
    _close_device_window(second)


# ------------------------------------------------------------ AppDownloadWorker

def test_app_download_worker_failure_leaves_no_partial_file(app, tmp_path):
    """A failed installer download leaves no partial file in
    Downloads."""
    from src.gui.workers import AppDownloadWorker

    dest = tmp_path / "Cut2Clip-Setup-1.0.6.exe"
    failures = []
    worker = AppDownloadWorker("https://github.com/setup.exe",
                               str(dest))
    worker.failed.connect(failures.append)
    with mock.patch("src.updates.urllib.request.urlopen",
                    side_effect=urllib.error.URLError("boom")):
        _run_worker(worker)
    assert failures, "worker should emit failed"
    assert "boom" in failures[0]
    assert not dest.exists()
    assert list(tmp_path.iterdir()) == []


def test_app_download_worker_empty_file_is_removed(app, tmp_path):
    """A download that "succeeds" with zero bytes is a failure
    too, and the empty file must not be left behind."""
    from src.gui.workers import AppDownloadWorker
    from tests.test_updates import FakeResponse

    dest = tmp_path / "Cut2Clip-Setup-1.0.6.exe"
    failures = []
    worker = AppDownloadWorker("https://github.com/setup.exe",
                               str(dest))
    worker.failed.connect(failures.append)
    with mock.patch("src.updates.urllib.request.urlopen",
                    return_value=FakeResponse(b"", content_length=0)):
        _run_worker(worker)
    assert failures, "worker should emit failed"
    assert "empty" in failures[0]
    assert not dest.exists()
