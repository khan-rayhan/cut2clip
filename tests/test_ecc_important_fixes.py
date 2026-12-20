"""Regression tests for the ECC audit Important findings (2026-12-13).

1. Installer download integrity (https/host allowlist, size cap,
   SHA-256 when the release API provides a digest).
2. MediaPipe model download corrupt guard (temp file, timeout,
   integrity check, atomic rename, corrupt file re-downloaded).
3. ffmpeg subprocess timeouts with stderr-tail reporting.
4. The inaccurate PERFORMANCE_AUDIT_SUMMARY.md is gone.
"""

import hashlib
import os
import subprocess
import sys
import urllib.error
from unittest import mock

import pytest

from src import framing, performance, updates
from tests.test_updates import FakeResponse, _json_response


# ------------------------------------------------- 1. installer integrity


def test_download_file_rejects_plain_http(tmp_path):
    with mock.patch("src.updates.urllib.request.urlopen") as urlopen:
        with pytest.raises(ValueError, match="https"):
            updates.download_file("http://github.com/x.exe",
                                  str(tmp_path / "x.exe"))
    urlopen.assert_not_called()
    assert list(tmp_path.iterdir()) == []


def test_download_file_rejects_disallowed_host(tmp_path):
    with mock.patch("src.updates.urllib.request.urlopen") as urlopen:
        with pytest.raises(ValueError, match="host"):
            updates.download_file(
                "https://evil.example/x.exe", str(tmp_path / "x.exe"),
                allowed_hosts=updates.INSTALLER_ALLOWED_HOSTS)
    urlopen.assert_not_called()
    assert list(tmp_path.iterdir()) == []


def test_download_file_size_cap_from_content_length(tmp_path):
    resp = FakeResponse(b"x" * 100, content_length=100)
    with mock.patch("src.updates.urllib.request.urlopen",
                    return_value=resp):
        with pytest.raises(ValueError, match="too large"):
            updates.download_file("https://github.com/x.exe",
                                  str(tmp_path / "x.exe"),
                                  max_bytes=10)
    assert list(tmp_path.iterdir()) == []


def test_download_file_size_cap_while_streaming(tmp_path):
    # No Content-Length: the cap must still trip mid-download.
    resp = FakeResponse(b"x" * 100)
    with mock.patch("src.updates.urllib.request.urlopen",
                    return_value=resp):
        with pytest.raises(ValueError, match="too large"):
            updates.download_file("https://github.com/x.exe",
                                  str(tmp_path / "x.exe"),
                                  max_bytes=10)
    assert list(tmp_path.iterdir()) == []


def test_download_file_sha256_match_and_mismatch(tmp_path):
    body = b"installer-bytes"
    digest = hashlib.sha256(body).hexdigest()
    dest = tmp_path / "setup.exe"
    with mock.patch("src.updates.urllib.request.urlopen",
                    return_value=FakeResponse(body,
                                              content_length=len(body))):
        updates.download_file("https://github.com/setup.exe", str(dest),
                              expected_sha256="sha256:" + digest)
    assert dest.read_bytes() == body

    dest2 = tmp_path / "setup2.exe"
    with mock.patch("src.updates.urllib.request.urlopen",
                    return_value=FakeResponse(body,
                                              content_length=len(body))):
        with pytest.raises(ValueError, match="SHA-256"):
            updates.download_file("https://github.com/setup.exe",
                                  str(dest2),
                                  expected_sha256="0" * 64)
    assert not dest2.exists()
    assert [p.name for p in tmp_path.iterdir()] == ["setup.exe"]


def test_download_file_empty_is_failure(tmp_path):
    with mock.patch("src.updates.urllib.request.urlopen",
                    return_value=FakeResponse(b"", content_length=0)):
        with pytest.raises(ValueError, match="empty"):
            updates.download_file("https://github.com/x.exe",
                                  str(tmp_path / "x.exe"))
    assert list(tmp_path.iterdir()) == []


def test_latest_release_carries_asset_digest_and_size():
    payload = {
        "tag_name": "v1.0.6",
        "name": "Cut2Clip v1.0.6",
        "body": "notes",
        "assets": [{
            "name": "Cut2Clip-Setup-1.0.6.exe",
            "browser_download_url":
                "https://github.com/khan-rayhan/cut2clip/releases/"
                "download/v1.0.6/Cut2Clip-Setup-1.0.6.exe",
            "digest": "sha256:" + "a" * 64,
            "size": 291445578,
        }],
    }
    with mock.patch("src.updates.urllib.request.urlopen",
                    return_value=_json_response(payload)):
        release = updates.latest_cut2clip_release()
    assert release["asset_digests"]["Cut2Clip-Setup-1.0.6.exe"] == (
        "sha256:" + "a" * 64)
    assert release["asset_sizes"]["Cut2Clip-Setup-1.0.6.exe"] == 291445578


# ------------------------------------------- 2. MediaPipe model guard


def _valid_model_bytes():
    # TFLite flatbuffer magic at bytes 4..8, padded past the
    # minimum plausible size for this model.
    return b"\x1c\x00\x00\x00TFL3" + b"\x00" * 60000


def test_mediapipe_model_download_is_atomic_and_validated(tmp_path):
    dest = tmp_path / "models" / "blaze_face_short_range.tflite"
    body = _valid_model_bytes()
    with mock.patch("urllib.request.urlopen",
                    return_value=FakeResponse(body,
                                              content_length=len(body))):
        path = framing._mediapipe_model_path(str(dest))
    assert path == str(dest)
    assert dest.read_bytes() == body
    assert [p.name for p in dest.parent.iterdir()] == [dest.name]


def test_mediapipe_corrupt_existing_model_is_redownloaded(tmp_path):
    dest = tmp_path / "blaze_face_short_range.tflite"
    dest.write_bytes(b"junk from an interrupted download")
    body = _valid_model_bytes()
    with mock.patch("urllib.request.urlopen",
                    return_value=FakeResponse(body,
                                              content_length=len(body))):
        framing._mediapipe_model_path(str(dest))
    assert dest.read_bytes() == body


def test_mediapipe_failed_download_leaves_no_final_file(tmp_path):
    dest = tmp_path / "blaze_face_short_range.tflite"
    with mock.patch("urllib.request.urlopen",
                    side_effect=urllib.error.URLError("dropped")):
        with pytest.raises(Exception):
            framing._mediapipe_model_path(str(dest))
    assert not dest.exists()
    assert list(tmp_path.iterdir()) == []


def test_mediapipe_invalid_download_is_rejected(tmp_path):
    dest = tmp_path / "blaze_face_short_range.tflite"
    body = b"<html>not a model</html>" + b"x" * 60000
    with mock.patch("urllib.request.urlopen",
                    return_value=FakeResponse(body,
                                              content_length=len(body))):
        with pytest.raises(Exception):
            framing._mediapipe_model_path(str(dest))
    assert not dest.exists()
    assert list(tmp_path.iterdir()) == []


# --------------------------------------------------- 3. ffmpeg timeouts


def test_ffmpeg_timeout_scales_with_duration_and_is_capped():
    assert performance.ffmpeg_timeout(40) >= 600
    assert performance.ffmpeg_timeout(None) >= 3600
    assert performance.ffmpeg_timeout(10 ** 9) <= 4 * 3600
    assert performance.ffmpeg_timeout(0) >= 300


def test_run_ffmpeg_timeout_reports_stderr_tail():
    exc = subprocess.TimeoutExpired(
        ["ffmpeg"], 5, output="", stderr="frame=1\nlast error line")
    with mock.patch("src.performance.subprocess.run", side_effect=exc):
        with pytest.raises(RuntimeError, match="timed out"):
            performance.run_ffmpeg(["ffmpeg", "-i", "x"], timeout=5,
                                   label="ffmpeg test")
    # The stderr tail must be in the message for diagnosis.
    with mock.patch("src.performance.subprocess.run", side_effect=exc):
        try:
            performance.run_ffmpeg(["ffmpeg"], timeout=5,
                                   label="ffmpeg test")
        except RuntimeError as err:
            assert "last error line" in str(err)


def test_run_ffmpeg_passes_timeout_through():
    proc = subprocess.CompletedProcess(["ffmpeg"], 0, "", "")
    with mock.patch("src.performance.subprocess.run",
                    return_value=proc) as run:
        result = performance.run_ffmpeg(["ffmpeg", "-i", "x"],
                                        timeout=123, label="ffmpeg")
    assert result is proc
    assert run.call_args.kwargs["timeout"] == 123


def test_run_ffmpeg_cancellation_stops_child_process():
    checks = []

    class CancelRequested(RuntimeError):
        pass

    def cancel():
        checks.append(True)
        raise CancelRequested("cancelled")

    with pytest.raises(CancelRequested, match="cancelled"):
        performance.run_ffmpeg(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            timeout=60, label="cancellable ffmpeg", cancel_cb=cancel)
    assert checks


# ------------------------------------------- 4. inaccurate audit file


def test_performance_audit_summary_removed():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    assert not os.path.exists(
        os.path.join(root, "PERFORMANCE_AUDIT_SUMMARY.md"))
