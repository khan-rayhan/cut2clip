"""Direct yt-dlp update for the frozen app: verified wheel from
PyPI into the user data dir, loaded in preference to the bundled
copy, with rollback. All network mocked; wheels are built locally.
"""

import hashlib
import json
import sys
import zipfile
from unittest import mock

import pytest

from src import updates


@pytest.fixture(autouse=True)
def _isolated_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("CUT2CLIP_DATA_DIR", str(tmp_path / "data"))
    # Reset module state so override activation is judged fresh,
    # and make sure no fake yt_dlp from a previous test lingers.
    monkeypatch.setattr(updates, "_bundled_ytdlp_version", None)
    monkeypatch.setattr(updates, "_active_override_version", None)
    yield
    for name in [n for n in sys.modules
                 if n == "yt_dlp" or n.startswith("yt_dlp.")]:
        del sys.modules[name]
    import importlib
    importlib.import_module("yt_dlp.version")


def _make_wheel(path, version="2099.01.01", extra=None, init_body=None):
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("yt_dlp/__init__.py",
                    init_body or "class YoutubeDL:\n    pass\n")
        zf.writestr("yt_dlp/version.py",
                    f"__version__ = {version!r}\n")
        zf.writestr(f"yt_dlp-{version}.dist-info/METADATA",
                    "Metadata-Version: 2.1\nName: yt-dlp\n")
        for name, body in (extra or {}).items():
            zf.writestr(name, body)
    return path


def _pypi_payload(wheel_bytes, version="2099.01.01"):
    return {
        "info": {"version": version},
        "urls": [{
            "packagetype": "bdist_wheel",
            "filename": f"yt_dlp-{version}-py3-none-any.whl",
            "url": "https://files.pythonhosted.org/packages/x/"
                   f"yt_dlp-{version}-py3-none-any.whl",
            "size": len(wheel_bytes),
            "digests": {"sha256": hashlib.sha256(wheel_bytes).hexdigest()},
        }],
    }


class _Resp:
    def __init__(self, payload):
        self._payload = payload
        self.headers = {"Content-Length": str(len(payload))}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def geturl(self):
        return "https://files.pythonhosted.org/packages/x/wheel.whl"

    def read(self, size=-1):
        if size is None or size < 0:
            data, self._payload = self._payload, b""
            return data
        data, self._payload = self._payload[:size], self._payload[size:]
        return data


def test_user_data_dir_windows(monkeypatch):
    monkeypatch.delenv("CUT2CLIP_DATA_DIR")
    monkeypatch.setenv("LOCALAPPDATA", r"C:\Users\me\AppData\Local")
    with mock.patch.object(sys, "platform", "win32"):
        assert "Cut2Clip" in str(updates.user_data_dir())
        assert updates.ytdlp_override_dir().name == "yt-dlp"


def test_latest_ytdlp_release_requires_sha256():
    payload = _pypi_payload(b"wheel-bytes")
    with mock.patch("src.updates._fetch_json", return_value=payload):
        rel = updates.latest_ytdlp_release()
    assert rel["version"] == "2099.01.01"
    assert rel["sha256"] == hashlib.sha256(b"wheel-bytes").hexdigest()
    assert rel["size"] == len(b"wheel-bytes")
    payload["urls"][0]["digests"] = {}
    with mock.patch("src.updates._fetch_json", return_value=payload):
        assert updates.latest_ytdlp_release() is None


def test_extract_wheel_rejects_traversal(tmp_path):
    wheel = _make_wheel(tmp_path / "w.whl",
                        extra={"../evil.py": "x", "yt_dlp/ok.py": "y"})
    with pytest.raises(ValueError):
        updates.extract_ytdlp_wheel(str(wheel), str(tmp_path / "out"))
    assert not (tmp_path / "evil.py").exists()


def test_extract_wheel_only_package(tmp_path):
    wheel = _make_wheel(tmp_path / "w.whl",
                        extra={"evil.py": "x"})
    version = updates.extract_ytdlp_wheel(
        str(wheel), str(tmp_path / "out"))
    assert version == "2099.01.01"
    assert (tmp_path / "out" / "yt_dlp" / "__init__.py").exists()
    assert not (tmp_path / "out" / "evil.py").exists()


def test_direct_update_installs_and_loads(tmp_path):
    wheel = _make_wheel(tmp_path / "w.whl")
    wheel_bytes = wheel.read_bytes()
    payload = _pypi_payload(wheel_bytes)
    phases = []
    with mock.patch("src.updates._fetch_json", return_value=payload), \
            mock.patch("src.updates.urllib.request.urlopen",
                       return_value=_Resp(wheel_bytes)):
        ok, message = updates.update_ytdlp_direct(
            progress_cb=lambda d, t, p: phases.append(p))
    assert ok, message
    assert "2099.01.01" in message
    assert "downloading" in phases and "installing" in phases
    # Loaded in this process, in preference to the bundled copy.
    assert updates.installed_ytdlp_version() == "2099.01.01"
    import yt_dlp
    assert hasattr(yt_dlp, "YoutubeDL")
    marker = json.loads(
        (updates.ytdlp_override_dir() / "current.json")
        .read_text())
    assert marker["version"] == "2099.01.01"
    assert marker["sha256"] == hashlib.sha256(wheel_bytes).hexdigest()


def test_direct_update_sha_mismatch_never_installs(tmp_path):
    wheel = _make_wheel(tmp_path / "w.whl")
    payload = _pypi_payload(b"different-bytes")
    payload["urls"][0]["size"] = len(wheel.read_bytes())
    with mock.patch("src.updates._fetch_json", return_value=payload), \
            mock.patch("src.updates.urllib.request.urlopen",
                       return_value=_Resp(wheel.read_bytes())):
        ok, message = updates.update_ytdlp_direct()
    assert not ok
    assert "SHA-256" in message
    assert not (updates.ytdlp_override_dir() / "yt_dlp").exists()


def test_direct_update_rollback_on_broken_wheel(tmp_path):
    # First a good install, then a newer wheel whose package
    # explodes on import: the good one must stay active.
    good = _make_wheel(tmp_path / "good.whl", version="2099.01.01")
    ok, msg = updates.install_ytdlp_wheel(str(good), "2099.01.01")
    assert ok, msg
    bad = _make_wheel(tmp_path / "bad.whl", version="2099.02.02",
                      init_body="raise RuntimeError('boom')\n")
    ok, msg = updates.install_ytdlp_wheel(str(bad), "2099.02.02")
    assert not ok
    assert updates.installed_ytdlp_version() == "2099.01.01"
    marker = json.loads(
        (updates.ytdlp_override_dir() / "current.json").read_text())
    assert marker["version"] == "2099.01.01"


def test_activate_ignores_override_older_than_bundled(tmp_path):
    wheel = _make_wheel(tmp_path / "w.whl", version="2000.01.01")
    ok, msg = updates.install_ytdlp_wheel(
        str(wheel), "2000.01.01", activate=False)
    assert ok, msg
    assert updates.activate_ytdlp_override() is False
    assert updates.installed_ytdlp_version() != "2000.01.01"


def test_update_method_frozen_is_direct():
    with mock.patch("src.updates.is_frozen", return_value=True):
        assert updates.update_method() == "direct"
    with mock.patch("src.updates.is_frozen", return_value=False):
        assert updates.update_method() == "pip"


def test_update_ytdlp_dispatches_by_method():
    with mock.patch("src.updates.is_frozen", return_value=True), \
            mock.patch("src.updates.update_ytdlp_direct",
                       return_value=(True, "direct")) as direct:
        assert updates.update_ytdlp() == (True, "direct")
        direct.assert_called_once()
    with mock.patch("src.updates.is_frozen", return_value=False), \
            mock.patch("src.updates.update_ytdlp_pip",
                       return_value=(True, "pip")) as pip:
        assert updates.update_ytdlp() == (True, "pip")
        pip.assert_called_once()
