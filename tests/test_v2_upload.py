"""v2 item 1: local file upload — probe, section cut, worker flow."""

import os
import subprocess

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from src import ingestion
from src.ingestion import IngestionError

DEMO = os.path.join(os.path.dirname(__file__), "..", "demo",
                    "rick-vertical-15s.mp4")


def _make_subject_video(path, duration=10):
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error",
         "-f", "lavfi", "-i",
         f"color=c=black:size=1280x720:rate=30:duration={duration}",
         "-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}",
         "-vf", "drawbox=x='min(100+80*t,1160)':y=260:w=120:h=200:color=white:t=fill",
         "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
         "-c:a", "aac", path],
        check=True)


def _make_long_video(path, duration=50):
    """50s video whose audio energy varies (amplitude-modulated
    sine), so the audio fallback finds real peaks."""
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error",
         "-f", "lavfi", "-i",
         f"color=c=black:size=1280x720:rate=30:duration={duration}",
         "-f", "lavfi", "-i",
         "aevalsrc='sin(2*PI*440*t)*abs(sin(2*PI*t/20))':"
         f"duration={duration}",
         "-vf", "drawbox=x=100:y=260:w=120:h=200:color=white:t=fill",
         "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
         "-c:a", "aac", path],
        check=True)


def _duration(path):
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", path], text=True)
    return float(out.strip())


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_is_local_video(tmp_path):
    vid = tmp_path / "clip.mp4"
    vid.write_bytes(b"x")
    assert ingestion.is_local_video(str(vid))
    assert ingestion.is_local_video("file://" + str(vid))
    txt = tmp_path / "notes.txt"
    txt.write_bytes(b"x")
    assert not ingestion.is_local_video(str(txt))
    assert not ingestion.is_local_video(
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    assert not ingestion.is_local_video(str(tmp_path / "missing.mp4"))
    assert not ingestion.is_local_video("")


def test_probe_local_demo():
    if not os.path.isfile(DEMO):
        pytest.skip("demo clip not in repo (demo/ is not pushed)")
    info = ingestion.probe_local(DEMO)
    assert info.duration is not None
    assert abs(info.duration - 15.0) < 0.5
    assert info.is_live is False
    assert info.heatmap == []
    assert info.auto_caption_urls == {}
    assert info.title == "rick-vertical-15s"


def test_probe_local_missing():
    with pytest.raises(IngestionError):
        ingestion.probe_local("/tmp/does-not-exist-cut2clip.mp4")


def test_probe_local_not_video(tmp_path):
    p = tmp_path / "a.txt"
    p.write_text("hi")
    with pytest.raises(IngestionError):
        ingestion.probe_local(str(p))


def test_extract_section_local(tmp_path):
    src = tmp_path / "src.mp4"
    _make_subject_video(str(src), duration=10)
    out = tmp_path / "section.mp4"
    ingestion.extract_section_local(str(src), 2.0, 4.0, str(out))
    assert out.exists() and out.stat().st_size > 0
    assert abs(_duration(str(out)) - 2.0) < 0.3


def test_has_audio_stream(tmp_path):
    src = tmp_path / "src.mp4"
    _make_subject_video(str(src), duration=2)
    assert ingestion.has_audio_stream(str(src))
    silent = tmp_path / "silent.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
         "color=c=black:size=320x240:rate=30:duration=2",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", str(silent)],
        check=True)
    assert not ingestion.has_audio_stream(str(silent))


def test_clips_worker_local_file(app, tmp_path):
    from PySide6.QtCore import QEventLoop, QTimer
    from src.gui.workers import ClipsWorker

    src = tmp_path / "long.mp4"
    _make_long_video(str(src))
    received = {}
    worker = ClipsWorker(str(src), top_n=3)
    worker.finished_windows.connect(
        lambda w: received.setdefault("windows", w))
    worker.failed.connect(lambda m: received.setdefault("error", m))
    loop = QEventLoop()
    worker.finished.connect(loop.quit)
    QTimer.singleShot(20000, loop.quit)
    worker.start()
    loop.exec()
    worker.wait(2000)
    assert "error" not in received, received.get("error")
    windows = received["windows"]
    assert windows, "audio fallback found no windows in a 50s file"
    assert all(0 <= w.start and w.end <= 50.5 for w in windows)
    assert all(w.source == "audio" for w in windows)


def test_probe_worker_local_file(app):
    if not os.path.isfile(DEMO):
        pytest.skip("demo clip not in repo (demo/ is not pushed)")
    from PySide6.QtCore import QEventLoop, QTimer
    from src.gui.workers import ProbeWorker

    received = {}
    worker = ProbeWorker(DEMO)
    worker.finished_info.connect(
        lambda info: received.setdefault("info", info))
    worker.failed.connect(lambda m: received.setdefault("error", m))
    loop = QEventLoop()
    worker.finished.connect(loop.quit)
    QTimer.singleShot(20000, loop.quit)
    worker.start()
    loop.exec()
    worker.wait(2000)
    assert "error" not in received, received.get("error")
    assert received["info"].duration is not None
    assert abs(received["info"].duration - 15.0) < 0.5
