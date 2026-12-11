"""Tests for src/updates.py. All network access is mocked —
nothing here hits the real network."""

import json
import subprocess
import sys
import urllib.error
from unittest import mock

from src import updates


class FakeResponse:
    """Minimal urlopen response: context manager, read(), headers."""

    def __init__(self, payload: bytes, content_length=None):
        self._payload = payload
        self.headers = {}
        if content_length is not None:
            self.headers["Content-Length"] = str(content_length)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, size=-1):
        if size is None or size < 0:
            data, self._payload = self._payload, b""
            return data
        data, self._payload = self._payload[:size], self._payload[size:]
        return data


def _json_response(obj):
    return FakeResponse(json.dumps(obj).encode("utf-8"))


# ---------------------------------------------------------------- versions


def test_parse_version():
    assert updates.parse_version("2026.11.23") == (2026, 11, 23)
    assert updates.parse_version("v1.0.5") == (1, 0, 5)
    assert updates.parse_version("1.0") == (1, 0)
    assert updates.parse_version("1.0.4rc1") == (1, 0, 4)
    assert updates.parse_version("") == ()
    assert updates.parse_version("abc") == ()
    assert updates.parse_version("  v2.3  ") == (2, 3)


def test_compare_versions():
    assert updates.compare_versions("1.0.4", "1.0.5") == -1
    assert updates.compare_versions("2026.11.23", "2026.11.23") == 0
    assert updates.compare_versions("1.0", "1.0.0") == 0
    assert updates.compare_versions("2.0", "1.9.9") == 1
    assert updates.compare_versions("v1.0.5", "1.0.4") == 1


def test_is_newer():
    assert updates.is_newer("2026.11.24", "2026.11.23")
    assert not updates.is_newer("2026.11.23", "2026.11.23")
    assert not updates.is_newer("1.0.4", "1.0.5")
    assert not updates.is_newer("", "1.0.5")
    assert not updates.is_newer("1.0.5", "")


# ------------------------------------------------------------------- yt-dlp


def test_installed_ytdlp_version():
    version = updates.installed_ytdlp_version()
    assert version and version[0].isdigit()
    assert updates.parse_version(version) != ()


def test_installed_ytdlp_version_missing():
    with mock.patch.dict(
            sys.modules, {"yt_dlp": None, "yt_dlp.version": None}):
        assert updates.installed_ytdlp_version() is None


def test_latest_ytdlp_version_ok():
    with mock.patch("src.updates.urllib.request.urlopen",
                    return_value=_json_response(
                        {"info": {"version": "2026.11.24"}})):
        assert updates.latest_ytdlp_version() == "2026.11.24"


def test_latest_ytdlp_version_no_network():
    with mock.patch("src.updates.urllib.request.urlopen",
                    side_effect=urllib.error.URLError("no network")):
        assert updates.latest_ytdlp_version() is None


def test_latest_ytdlp_version_bad_payload():
    with mock.patch("src.updates.urllib.request.urlopen",
                    return_value=FakeResponse(b"not json")):
        assert updates.latest_ytdlp_version() is None
    with mock.patch("src.updates.urllib.request.urlopen",
                    return_value=_json_response({"info": {}})):
        assert updates.latest_ytdlp_version() is None


def test_update_method_frozen_vs_source():
    with mock.patch("src.updates.is_frozen", return_value=True):
        assert updates.update_method() == "release"
    with mock.patch("src.updates.is_frozen", return_value=False):
        assert updates.update_method() == "pip"


def test_update_ytdlp_pip_success():
    proc = mock.Mock(returncode=0, stdout="Successfully installed",
                     stderr="")
    with mock.patch("src.updates.subprocess.run",
                    return_value=proc) as run:
        ok, message = updates.update_ytdlp_pip()
    assert ok
    assert "Successfully installed" in message
    assert run.call_args.args[0][:4] == [
        sys.executable, "-m", "pip", "install"]


def test_update_ytdlp_pip_failure():
    proc = mock.Mock(returncode=1, stdout="", stderr="ERROR: no network")
    with mock.patch("src.updates.subprocess.run", return_value=proc):
        ok, message = updates.update_ytdlp_pip()
    assert not ok
    assert "no network" in message


def test_update_ytdlp_pip_timeout():
    with mock.patch("src.updates.subprocess.run",
                    side_effect=subprocess.TimeoutExpired("pip", 300)):
        ok, message = updates.update_ytdlp_pip()
    assert not ok
    assert "timed out" in message


# ------------------------------------------------------------- Cut2Clip app


def _release_payload(**overrides):
    payload = {
        "tag_name": "v1.0.6",
        "name": "Cut2Clip v1.0.6",
        "body": "Bug fixes and new features.",
        "assets": [
            {"name": "Cut2Clip-Setup-1.0.6.exe",
             "browser_download_url": "https://example.invalid/setup.exe"},
        ],
    }
    payload.update(overrides)
    return payload


def test_latest_cut2clip_release_ok():
    with mock.patch("src.updates.urllib.request.urlopen",
                    return_value=_json_response(_release_payload())):
        release = updates.latest_cut2clip_release()
    assert release is not None
    assert release["tag"] == "v1.0.6"
    assert release["version"] == "1.0.6"
    assert release["notes"] == "Bug fixes and new features."
    assert release["assets"]["Cut2Clip-Setup-1.0.6.exe"] == (
        "https://example.invalid/setup.exe")


def test_latest_cut2clip_release_errors():
    with mock.patch("src.updates.urllib.request.urlopen",
                    side_effect=urllib.error.URLError("no network")):
        assert updates.latest_cut2clip_release() is None
    with mock.patch("src.updates.urllib.request.urlopen",
                    return_value=FakeResponse(b"not json")):
        assert updates.latest_cut2clip_release() is None
    with mock.patch("src.updates.urllib.request.urlopen",
                    return_value=_json_response({"name": "no tag"})):
        assert updates.latest_cut2clip_release() is None


def test_check_cut2clip_update_available():
    with mock.patch("src.updates.urllib.request.urlopen",
                    return_value=_json_response(_release_payload())):
        result = updates.check_cut2clip_update("1.0.5")
    assert result is not None
    assert result["available"] is True
    assert result["version"] == "1.0.6"


def test_check_cut2clip_update_up_to_date():
    # Local 1.0.5 is newer than the latest public release (1.0.4):
    # a live check today must report up to date, not an update.
    with mock.patch("src.updates.urllib.request.urlopen",
                    return_value=_json_response(
                        _release_payload(tag_name="v1.0.4"))):
        result = updates.check_cut2clip_update("1.0.5")
    assert result is not None
    assert result["available"] is False


def test_check_cut2clip_update_unreachable():
    with mock.patch("src.updates.urllib.request.urlopen",
                    side_effect=urllib.error.URLError("no network")):
        assert updates.check_cut2clip_update("1.0.5") is None


def test_installer_asset_name():
    assert updates.installer_asset_name("1.0.6") == "Cut2Clip-Setup-1.0.6.exe"


def test_download_file(tmp_path):
    body = b"0123456789"
    chunks = [body[:5], body[5:], b""]
    resp = FakeResponse(b"", content_length=len(body))
    resp.read = lambda size=-1: chunks.pop(0)
    seen = []
    with mock.patch("src.updates.urllib.request.urlopen",
                    return_value=resp):
        dest = updates.download_file("https://example.invalid/setup.exe",
                                     str(tmp_path / "setup.exe"),
                                     progress_cb=lambda d, t: seen.append((d, t)))
    assert (tmp_path / "setup.exe").read_bytes() == body
    assert seen[-1] == (10, 10)
    assert seen[0] == (5, 10)


def test_download_file_failure(tmp_path):
    with mock.patch("src.updates.urllib.request.urlopen",
                    side_effect=urllib.error.URLError("boom")):
        try:
            updates.download_file("https://example.invalid/x",
                                  str(tmp_path / "x.exe"))
        except Exception as exc:
            assert "boom" in str(exc)
        else:
            raise AssertionError("download should have raised")
    assert not (tmp_path / "x.exe").exists()
    # No temp file left beside the destination either: on Windows
    # an open temp file cannot be unlinked, so the failure path
    # must close it before deleting it (see download_file).
    assert list(tmp_path.iterdir()) == []


def test_download_file_mid_download_failure_leaves_no_partial(tmp_path):
    """A download that dies after some bytes: no partial file at
    the destination, and no temp file left beside it."""
    chunks = [b"0123456789"]

    class FailingResponse(FakeResponse):
        def read(self, size=-1):
            if chunks:
                return chunks.pop(0)
            raise urllib.error.URLError("connection dropped")

    dest = tmp_path / "setup.exe"
    with mock.patch("src.updates.urllib.request.urlopen",
                    return_value=FailingResponse(b"", content_length=100)):
        try:
            updates.download_file("https://example.invalid/setup.exe",
                                  str(dest))
        except Exception as exc:
            assert "dropped" in str(exc)
        else:
            raise AssertionError("download should have raised")
    assert not dest.exists()
    assert list(tmp_path.iterdir()) == []


def test_download_file_failure_keeps_existing_destination(tmp_path):
    """A failed re-download must not clobber the complete file
    already at the destination."""
    dest = tmp_path / "setup.exe"
    dest.write_bytes(b"old-complete-installer")
    with mock.patch("src.updates.urllib.request.urlopen",
                    side_effect=urllib.error.URLError("boom")):
        try:
            updates.download_file("https://example.invalid/x", str(dest))
        except urllib.error.URLError:
            pass
        else:
            raise AssertionError("download should have raised")
    assert dest.read_bytes() == b"old-complete-installer"


def test_update_ytdlp_pip_frozen_refuses(monkeypatch):
    """Frozen (installed) app: update_ytdlp_pip enforces its own
    "source runs only" rule instead of relying on the GUI guard
    — pip is never run."""
    monkeypatch.setattr(updates, "is_frozen", lambda: True)
    run_pip = mock.Mock(side_effect=AssertionError("pip must not run"))
    monkeypatch.setattr(updates, "_run_pip", run_pip)
    monkeypatch.setattr(updates, "_pip_upgrade_ytdlp", run_pip)
    ok, message = updates.update_ytdlp_pip()
    assert ok is False
    assert "bundled" in message
    run_pip.assert_not_called()


def test_update_ytdlp_pip_frozen_refuses_with_callback(monkeypatch):
    """The frozen refusal applies on the progress-callback path too."""
    monkeypatch.setattr(updates, "is_frozen", lambda: True)
    ok, _message = updates.update_ytdlp_pip(
        progress_cb=lambda *args: None)
    assert ok is False
