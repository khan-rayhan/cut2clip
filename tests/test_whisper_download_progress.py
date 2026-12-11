"""Whisper model download with real MB progress (see captions.py).

All network is mocked: the Hub API and the HTTP download are fakes,
so these tests run offline and never touch the real HF cache — the
cache root is pointed at tmp_path via HF_HUB_CACHE.
"""

import io
import os
import sys
import types
import urllib.request
from types import SimpleNamespace

import pytest

from src import captions
from src.pipeline import process_clip

TINY_FILES = {
    "config.json": 100,
    "model.bin": 3_000_000,
    "tokenizer.json": 2000,
    "vocabulary.txt": 500,
}
TINY_TOTAL = sum(TINY_FILES.values())


def _fake_hub(monkeypatch, files=None, error=None):
    """Fake huggingface_hub.HfApi: model_info returns *files* as
    siblings, or raises *error* (offline)."""
    import huggingface_hub

    if files is None:
        files = TINY_FILES

    class FakeApi:
        def model_info(self, repo_id, files_metadata=False):
            if error is not None:
                raise error
            return SimpleNamespace(siblings=[
                SimpleNamespace(rfilename=name, size=size)
                for name, size in files.items()
            ])

    monkeypatch.setattr(huggingface_hub, "HfApi", FakeApi)


def _fake_http(monkeypatch, contents, fail_after=None):
    """Fake urllib.request.urlopen serving *contents* (filename ->
    bytes). ``fail_after`` is (filename, chunks) — that file raises
    mid-download after that many chunks. Returns the list of
    requested URLs."""
    requested = []

    class FakeResponse:
        def __init__(self, data):
            self._buf = io.BytesIO(data)

        def read(self, n=-1):
            return self._buf.read(n)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    class FailingResponse(FakeResponse):
        def __init__(self, data, chunks):
            super().__init__(data)
            self._chunks = chunks

        def read(self, n=-1):
            if self._chunks <= 0:
                raise ConnectionError("connection reset by peer")
            self._chunks -= 1
            return self._buf.read(n)

    def fake_urlopen(req, timeout=None):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        requested.append(url)
        name = urllib.request.unquote(url.rsplit("/", 1)[-1])
        if fail_after and name == fail_after[0]:
            return FailingResponse(contents[name], fail_after[1])
        return FakeResponse(contents[name])

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    return requested


def _seed_cache(tmp_path, files=TINY_FILES, snapshot="abc123"):
    """A complete cached model under a fake HF cache root."""
    snap = (tmp_path / "hub" / "models--Systran--faster-whisper-tiny"
            / "snapshots" / snapshot)
    snap.mkdir(parents=True)
    for name, size in files.items():
        (snap / name).write_bytes(b"x" * size)
    return snap


@pytest.fixture
def fake_cache(monkeypatch, tmp_path):
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))
    return tmp_path


def test_cached_model_returns_instantly_no_network(fake_cache,
                                                   monkeypatch):
    snap = _seed_cache(fake_cache)
    # Any network attempt is a failure.
    _fake_hub(monkeypatch, error=AssertionError("hub API must not run"))
    monkeypatch.setattr(urllib.request, "urlopen",
                        lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError("HTTP must not run")))
    seen = []
    assert captions.ensure_model_downloaded(
        "tiny", progress_cb=lambda d, t: seen.append((d, t))) == str(snap)
    assert seen == [], "cached model must not report download progress"


def test_full_download_reports_mb_progress(fake_cache, monkeypatch):
    _fake_hub(monkeypatch)
    contents = {name: bytes([i % 251]) * size
                for i, (name, size) in enumerate(TINY_FILES.items())}
    requested = _fake_http(monkeypatch, contents)
    seen = []
    dest = captions.ensure_model_downloaded(
        "tiny", progress_cb=lambda d, t: seen.append((d, t)))
    assert dest.endswith(os.path.join("snapshots", "cut2clip"))
    downloaded = [d for d, _t in seen]
    totals = {t for _d, t in seen}
    assert seen[0] == (0, TINY_TOTAL)
    assert totals == {TINY_TOTAL}
    assert downloaded == sorted(downloaded), "progress must not go back"
    assert downloaded[-1] == TINY_TOTAL
    assert all(0 <= d <= TINY_TOTAL for d in downloaded)
    for name, size in TINY_FILES.items():
        path = os.path.join(dest, name)
        assert os.path.getsize(path) == size
        assert open(path, "rb").read() == contents[name]
    assert len(requested) == len(TINY_FILES)
    # Second call: already cached, no network at all.
    monkeypatch.setattr(urllib.request, "urlopen",
                        lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError("HTTP must not run")))
    assert captions.ensure_model_downloaded("tiny") == dest


def test_resume_skips_already_downloaded_file(fake_cache, monkeypatch):
    _fake_hub(monkeypatch)
    dest_dir = (fake_cache / "hub" / "models--Systran--faster-whisper-tiny"
                / "snapshots" / "cut2clip")
    dest_dir.mkdir(parents=True)
    (dest_dir / "config.json").write_bytes(b"c" * TINY_FILES["config.json"])
    contents = {name: bytes([7]) * size
                for name, size in TINY_FILES.items()}
    requested = _fake_http(monkeypatch, contents)
    seen = []
    captions.ensure_model_downloaded(
        "tiny", progress_cb=lambda d, t: seen.append((d, t)))
    assert not any(u.endswith("config.json") for u in requested)
    assert seen[0] == (0, TINY_TOTAL)
    assert TINY_FILES["config.json"] in [d for d, _ in seen]
    assert seen[-1][0] == TINY_TOTAL


def test_missing_content_length_reports_downloaded_mb(fake_cache,
                                                     monkeypatch):
    # Hub reports no sizes: total is None, progress still reports
    # the downloaded MB as it grows.
    _fake_hub(monkeypatch, files={name: None for name in TINY_FILES})
    contents = {name: bytes([3]) * size
                for name, size in TINY_FILES.items()}
    _fake_http(monkeypatch, contents)
    seen = []
    dest = captions.ensure_model_downloaded(
        "tiny", progress_cb=lambda d, t: seen.append((d, t)))
    assert all(t is None for _d, t in seen)
    downloaded = [d for d, _ in seen]
    assert downloaded[0] == 0 and downloaded[-1] == TINY_TOTAL
    assert downloaded == sorted(downloaded)
    for name, size in TINY_FILES.items():
        assert os.path.getsize(os.path.join(dest, name)) == size


def test_download_failure_cleans_up_partial_files(fake_cache,
                                                  monkeypatch):
    _fake_hub(monkeypatch)
    contents = {name: bytes([9]) * size
                for name, size in TINY_FILES.items()}
    _fake_http(monkeypatch, contents, fail_after=("model.bin", 1))
    with pytest.raises(RuntimeError) as excinfo:
        captions.ensure_model_downloaded("tiny")
    assert "not cached and could not be downloaded" in str(excinfo.value)
    assert "Connect to the internet" in str(excinfo.value)
    dest_dir = (fake_cache / "hub" / "models--Systran--faster-whisper-tiny"
                / "snapshots" / "cut2clip")
    leftovers = [p.name for p in dest_dir.iterdir()] if dest_dir.exists() \
        else []
    assert not any("cut2clip-tmp" in name for name in leftovers), \
        f"partial temp file left behind: {leftovers}"
    assert "model.bin" not in leftovers, \
        "partial model.bin left behind"
    # The file that finished before the failure is complete, not partial.
    assert "config.json" in leftovers


def test_offline_and_missing_model_raises_clear_error(fake_cache,
                                                      monkeypatch):
    import huggingface_hub
    _fake_hub(monkeypatch, error=ConnectionError("no route to host"))
    monkeypatch.setattr(huggingface_hub, "list_repo_files",
                        lambda *a, **k: (_ for _ in ()).throw(
                            ConnectionError("no route to host")))
    monkeypatch.setattr(urllib.request, "urlopen",
                        lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError("HTTP must not run")))
    with pytest.raises(RuntimeError) as excinfo:
        captions.ensure_model_downloaded("tiny")
    assert "not cached and could not be downloaded" in str(excinfo.value)
    assert "Connect to the internet" in str(excinfo.value)


def test_offline_but_cached_model_still_works(fake_cache, monkeypatch):
    snap = _seed_cache(fake_cache)
    _fake_hub(monkeypatch, error=ConnectionError("no route to host"))
    assert captions.ensure_model_downloaded("tiny") == str(snap)


def test_local_directory_model_is_used_as_is(tmp_path):
    folder = tmp_path / "my-model"
    folder.mkdir()
    assert captions.ensure_model_downloaded(str(folder)) == str(folder)


def test_bad_model_name_rejected():
    with pytest.raises(ValueError):
        captions.ensure_model_downloaded("../tiny")


def test_transcribe_words_passes_local_dir_to_whisper(fake_cache,
                                                      monkeypatch):
    snap = _seed_cache(fake_cache)
    seen = {}

    class FakeModel:
        def __init__(self, model_path, **kwargs):
            seen["model_path"] = model_path

        def transcribe(self, path, word_timestamps=True, beam_size=1,
                       language=None):
            class Segment:
                words = []

            return ([Segment()], None)

    fake_mod = types.ModuleType("faster_whisper")
    fake_mod.WhisperModel = FakeModel
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_mod)
    monkeypatch.setattr(captions, "_WHISPER_CACHE_KEY", None)
    monkeypatch.setattr(captions, "_WHISPER_CACHE_MODEL", None)
    captions.transcribe_words("x.mp4", model="tiny", device="cpu")
    assert seen["model_path"] == str(snap)


# ---------------------------------------------------------------- pipeline

def _make_subject_video(path, duration=2):
    import subprocess
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error",
         "-f", "lavfi", "-i",
         f"color=c=black:size=1280x720:rate=30:duration={duration}",
         "-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}",
         "-vf", "drawbox=x=100:y=260:w=120:h=200:color=white:t=fill",
         "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
         "-c:a", "aac", path],
        check=True)


def test_pipeline_download_progress_flows_to_progress_cb(tmp_path,
                                                         monkeypatch):
    _make_subject_video(str(tmp_path / "src.mp4"))
    out = tmp_path / "vertical.mp4"

    def fake_transcribe(path, model="tiny", device="auto", cpu_threads=0,
                        language=None, model_progress_cb=None):
        model_progress_cb(24_500_000, 75_500_000)
        model_progress_cb(75_500_000, 75_500_000)
        return [(0.1, 0.5, "hello")]

    monkeypatch.setattr(captions, "transcribe_words", fake_transcribe)
    seen = []
    logs = []
    process_clip(str(tmp_path / "src.mp4"), str(out), do_captions=True,
                 do_reframe=False, log=logs.append,
                 progress_cb=lambda frac, label: seen.append((frac, label)))
    assert out.exists()
    mb_labels = [(f, label) for f, label in seen
                 if "Downloading Whisper model" in label]
    assert mb_labels, "no download progress reached progress_cb"
    assert any("24.5 / 75.5 MB" in label for _f, label in mb_labels)
    assert any("75.5 / 75.5 MB" in label for _f, label in mb_labels)
    # Download progress lives inside the transcribe 0–30% span.
    assert all(0.0 <= f <= 0.30 for f, _ in mb_labels)
    fracs = [f for f, _ in seen]
    assert fracs == sorted(fracs), "progress must not go backwards"
    assert fracs[-1] == 1.0
    assert not any("no download progress was reported" in line
                   for line in logs)


def test_pipeline_fallback_note_when_download_reports_nothing(
        tmp_path, monkeypatch):
    _make_subject_video(str(tmp_path / "src.mp4"))
    out = tmp_path / "vertical.mp4"

    def fake_transcribe(path, **kwargs):
        # A download happened, but the download path reported
        # nothing (e.g. an older transcribe path).
        return [(0.1, 0.5, "hello")]

    monkeypatch.setattr(captions, "transcribe_words", fake_transcribe)
    import src.doctor as doctor
    monkeypatch.setattr(doctor, "_whisper_cache_status",
                        lambda: (False, "nothing cached"))
    logs = []
    process_clip(str(tmp_path / "src.mp4"), str(out), do_captions=True,
                 do_reframe=False, log=logs.append)
    assert out.exists()
    assert any("no download progress was reported" in line for line in logs)
