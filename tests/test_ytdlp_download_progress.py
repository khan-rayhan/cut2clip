"""Tests for the yt-dlp download-with-progress update flow.

All network access is mocked — nothing here hits the real
network. Covers the wheel URL pick, the MB progress values
reported while the wheel downloads, the missing-Content-Length
case, wheel download failure (clear error + temp file removed),
pip failure after a good download (temp file removed), and the
worker/GUI progress signal with MB labels."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import sys
import time
from unittest import mock

import pytest
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from src import updates
from src.gui.main_window import MainWindow
from src.gui.workers import YtDlpUpdateWorker

_MB = 1024 * 1024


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


def _pypi_payload(urls):
    return {"info": {"version": "2026.12.6"}, "urls": urls}


def _wheel(filename, url):
    return {"filename": filename, "packagetype": "bdist_wheel",
            "url": url}


# ------------------------------------------------------- wheel URL picking


def test_wheel_url_prefers_py3_none_any():
    payload = _pypi_payload([
        {"filename": "yt_dlp-2026.12.6.tar.gz",
         "packagetype": "sdist",
         "url": "https://example.invalid/yt-dlp.tar.gz"},
        _wheel("yt_dlp-2026.12.6-py3-none-any.whl",
               "https://example.invalid/any.whl"),
        _wheel("yt_dlp-2026.12.6-py312-none-any.whl",
               "https://example.invalid/cp312.whl"),
    ])
    with mock.patch("src.updates._fetch_json", return_value=payload):
        assert updates.latest_ytdlp_wheel_url() == (
            "https://example.invalid/any.whl")


def test_wheel_url_falls_back_to_only_wheel():
    payload = _pypi_payload([
        _wheel("yt_dlp-2026.12.6-py312-none-any.whl",
               "https://example.invalid/cp312.whl"),
    ])
    with mock.patch("src.updates._fetch_json", return_value=payload):
        assert updates.latest_ytdlp_wheel_url() == (
            "https://example.invalid/cp312.whl")


def test_wheel_url_none_without_wheels_or_network():
    payload = _pypi_payload([
        {"filename": "yt_dlp-2026.12.6.tar.gz",
         "packagetype": "sdist",
         "url": "https://example.invalid/yt-dlp.tar.gz"},
    ])
    with mock.patch("src.updates._fetch_json", return_value=payload):
        assert updates.latest_ytdlp_wheel_url() is None
    with mock.patch("src.updates._fetch_json", return_value=None):
        assert updates.latest_ytdlp_wheel_url() is None
    with mock.patch("src.updates._fetch_json", return_value={"info": {}}):
        assert updates.latest_ytdlp_wheel_url() is None


# ------------------------------------------------- download-then-install flow


def _mock_wheel_download(total=_MB * 18, with_total=True):
    """A fake download_file: writes dummy bytes and reports
    progress in two chunks, capturing the wheel path."""
    seen = {}

    def fake_download(url, dest_path, progress_cb=None, timeout=30.0,
                      **integrity_kwargs):
        seen["url"] = url
        seen["path"] = dest_path
        with open(dest_path, "wb") as out:
            out.write(b"\0" * 1024)
        if progress_cb is not None:
            progress_cb(_MB * 6, total if with_total else None)
            progress_cb(_MB * 18, total if with_total else None)
        return dest_path

    return seen, fake_download


def test_update_downloads_wheel_with_mb_progress(tmp_path):
    seen, fake_download = _mock_wheel_download()
    events = []
    proc = mock.Mock(returncode=0, stdout="Successfully installed",
                     stderr="")
    with mock.patch("src.updates.latest_ytdlp_wheel_url",
                    return_value="https://example.invalid/yt-dlp.whl"), \
            mock.patch("src.updates.download_file",
                       side_effect=fake_download), \
            mock.patch("src.updates.subprocess.run",
                       return_value=proc) as run:
        ok, message = updates.update_ytdlp_pip(
            progress_cb=lambda d, t, p: events.append((d, t, p)))
    assert ok
    assert "Successfully installed" in message
    assert seen["url"] == "https://example.invalid/yt-dlp.whl"
    assert seen["path"].endswith(".whl")
    # The wheel is installed from the local file, then deleted.
    assert run.call_args.args[0][:4] == [
        sys.executable, "-m", "pip", "install"]
    assert run.call_args.args[0][4] == seen["path"]
    assert not os.path.exists(seen["path"])
    assert events == [
        (_MB * 6, _MB * 18, "downloading"),
        (_MB * 18, _MB * 18, "downloading"),
        (0, None, "installing"),
    ]


def test_update_progress_without_content_length():
    seen, fake_download = _mock_wheel_download(with_total=False)
    events = []
    proc = mock.Mock(returncode=0, stdout="ok", stderr="")
    with mock.patch("src.updates.latest_ytdlp_wheel_url",
                    return_value="https://example.invalid/yt-dlp.whl"), \
            mock.patch("src.updates.download_file",
                       side_effect=fake_download), \
            mock.patch("src.updates.subprocess.run", return_value=proc):
        ok, _ = updates.update_ytdlp_pip(
            progress_cb=lambda d, t, p: events.append((d, t, p)))
    assert ok
    assert events[0] == (_MB * 6, None, "downloading")
    assert events[1] == (_MB * 18, None, "downloading")
    assert not os.path.exists(seen["path"])


def test_update_wheel_download_failure_removes_temp_file():
    seen = {}

    def failing_download(url, dest_path, progress_cb=None, timeout=30.0,
                         **integrity_kwargs):
        seen["path"] = dest_path
        raise OSError("connection reset")

    with mock.patch("src.updates.latest_ytdlp_wheel_url",
                    return_value="https://example.invalid/yt-dlp.whl"), \
            mock.patch("src.updates.download_file",
                       side_effect=failing_download), \
            mock.patch("src.updates.subprocess.run") as run:
        ok, message = updates.update_ytdlp_pip(progress_cb=lambda *a: None)
    assert not ok
    assert "download" in message.lower()
    assert "connection reset" in message
    # No half-downloaded wheel is left behind, and pip never ran.
    assert not os.path.exists(seen["path"])
    run.assert_not_called()


def test_update_pip_failure_after_good_download_removes_temp_file():
    seen, fake_download = _mock_wheel_download()
    proc = mock.Mock(returncode=1, stdout="",
                     stderr="ERROR: bad wheel")
    with mock.patch("src.updates.latest_ytdlp_wheel_url",
                    return_value="https://example.invalid/yt-dlp.whl"), \
            mock.patch("src.updates.download_file",
                       side_effect=fake_download), \
            mock.patch("src.updates.subprocess.run", return_value=proc):
        ok, message = updates.update_ytdlp_pip(progress_cb=lambda *a: None)
    assert not ok
    assert "bad wheel" in message
    assert not os.path.exists(seen["path"])


def test_update_falls_back_to_plain_pip_without_wheel_url():
    events = []
    proc = mock.Mock(returncode=0, stdout="Successfully installed",
                     stderr="")
    with mock.patch("src.updates.latest_ytdlp_wheel_url",
                    return_value=None), \
            mock.patch("src.updates.download_file") as download, \
            mock.patch("src.updates.subprocess.run",
                       return_value=proc) as run:
        ok, message = updates.update_ytdlp_pip(
            progress_cb=lambda d, t, p: events.append((d, t, p)))
    assert ok
    assert "Successfully installed" in message
    download.assert_not_called()
    assert run.call_args.args[0] == [
        sys.executable, "-m", "pip", "install", "--upgrade", "yt-dlp"]
    assert events == [(0, None, "installing")]


def test_update_no_callback_keeps_plain_pip_and_no_network():
    """Backward compatibility: with no callback there is no PyPI
    metadata fetch at all — the old direct upgrade runs, which
    is what the pre-existing tests rely on."""
    proc = mock.Mock(returncode=0, stdout="Successfully installed",
                     stderr="")
    with mock.patch("src.updates._fetch_json",
                    side_effect=AssertionError("no network fetch")), \
            mock.patch("src.updates.subprocess.run",
                       return_value=proc) as run:
        ok, message = updates.update_ytdlp_pip()
    assert ok
    assert "Successfully installed" in message
    assert run.call_args.args[0] == [
        sys.executable, "-m", "pip", "install", "--upgrade", "yt-dlp"]


# ------------------------------------------------------------- worker + GUI


def _fake_update_with_progress(progress_cb):
    progress_cb(13002342, 19100000, "downloading")
    progress_cb(13002342, None, "downloading")
    progress_cb(0, None, "installing")
    return True, "Successfully installed yt-dlp-2026.12.6"


def test_worker_progress_signal_emits_mb_labels(app):
    labels = []

    def fake_update(timeout=300.0, progress_cb=None):
        return _fake_update_with_progress(progress_cb)

    worker = YtDlpUpdateWorker()
    worker.progress.connect(lambda pct, label: labels.append((pct, label)))
    results = []
    worker.finished_update.connect(lambda ok, msg: results.append((ok, msg)))
    with mock.patch("src.updates.update_ytdlp_pip",
                    side_effect=fake_update):
        _run_worker(worker)
    assert labels == [
        (68, "12.4 / 18.2 MB"),
        (0, "12.4 MB"),
        (0, "Installing…"),
    ]
    assert results == [(True, "Successfully installed yt-dlp-2026.12.6")]


def test_main_window_ytdlp_progress_slot(app):
    window = MainWindow(settings_org="ShortsAppTest",
                        settings_app="TestYtDlpProgress")
    window._on_ytdlp_update_progress(68, "12.4 / 18.2 MB")
    assert window.statusBar().currentMessage() == (
        "Downloading yt-dlp update — 68% (12.4 / 18.2 MB)")
    window._on_ytdlp_update_progress(0, "12.4 MB")
    assert window.statusBar().currentMessage() == (
        "Downloading yt-dlp update (12.4 MB)")
    window._on_ytdlp_update_progress(0, "Installing…")
    assert window.statusBar().currentMessage() == "Installing yt-dlp…"
    window.close()
