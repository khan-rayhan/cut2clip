"""Update checks: yt-dlp (via PyPI) and Cut2Clip itself (via the
public GitHub releases API).

Pure functions only — no Qt in this module, so the logic is
unit-testable without a GUI. Every network call has a short
timeout and returns None on any failure: no network must never
crash the app or pop up a dialog.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

PYPI_YTDLP_URL = "https://pypi.org/pypi/yt-dlp/json"
GITHUB_LATEST_RELEASE_URL = (
    "https://api.github.com/repos/khan-rayhan/cut2clip/releases/latest"
)
_USER_AGENT = "Cut2Clip"

# ---------------------------------------------------------------- versions


def parse_version(value: str) -> tuple:
    """Parse a version string into a tuple of ints.

    A leading "v" is stripped ("v1.0.5" -> (1, 0, 5)) and any
    non-numeric tail is dropped ("1.0.4rc1" -> (1, 0, 4)).
    Anything unparsable yields an empty tuple.
    """
    if not value:
        return ()
    value = str(value).strip().lstrip("vV")
    parts = []
    for chunk in value.split("."):
        digits = ""
        for char in chunk:
            if char.isdigit():
                digits += char
            else:
                break
        if not digits:
            break
        parts.append(int(digits))
    return tuple(parts)


def compare_versions(a: str, b: str) -> int:
    """Compare two version strings: -1 if a < b, 0 if equal, 1 if a > b.

    Missing parts count as zero, so "1.0" equals "1.0.0".
    """
    pa, pb = parse_version(a), parse_version(b)
    width = max(len(pa), len(pb))
    pa = pa + (0,) * (width - len(pa))
    pb = pb + (0,) * (width - len(pb))
    if pa < pb:
        return -1
    if pa > pb:
        return 1
    return 0


def is_newer(latest: str, current: str) -> bool:
    """True when ``latest`` is a strictly newer version than ``current``."""
    if not latest or not current:
        return False
    return compare_versions(latest, current) > 0


# ------------------------------------------------------------------- yt-dlp


def installed_ytdlp_version() -> str | None:
    """The yt-dlp version bundled/available here, or None."""
    try:
        from yt_dlp.version import __version__
    except Exception:
        return None
    return __version__ or None


def _fetch_json(url: str, timeout: float) -> dict | None:
    """GET a JSON document, or None on any network/parse failure."""
    request = urllib.request.Request(
        url, headers={"User-Agent": _USER_AGENT,
                      "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def latest_ytdlp_version(timeout: float = 10.0) -> str | None:
    """The newest yt-dlp version on PyPI, or None if unreachable."""
    data = _fetch_json(PYPI_YTDLP_URL, timeout)
    if not data:
        return None
    try:
        version = data["info"]["version"]
    except (KeyError, TypeError):
        return None
    return str(version) if version else None


def is_frozen() -> bool:
    """True when running from the PyInstaller bundle, where pip
    cannot update the bundled yt-dlp."""
    return bool(getattr(sys, "frozen", False))


def update_method() -> str:
    """How yt-dlp should be updated: "pip" when running from
    source, "release" when frozen (updates ship with the next
    Cut2Clip release)."""
    return "release" if is_frozen() else "pip"


def latest_ytdlp_wheel_url(timeout: float = 10.0) -> str | None:
    """The download URL of the latest yt-dlp wheel on PyPI, or
    None if PyPI is unreachable or ships no wheel. Prefers the
    pure-Python (py3-none-any) wheel when there is a choice."""
    data = _fetch_json(PYPI_YTDLP_URL, timeout)
    if not data or not isinstance(data, dict):
        return None
    wheels = []
    for entry in data.get("urls") or []:
        if not isinstance(entry, dict):
            continue
        if entry.get("packagetype") != "bdist_wheel":
            continue
        url = entry.get("url")
        filename = entry.get("filename") or ""
        if url and filename.endswith(".whl"):
            wheels.append((filename, url))
    if not wheels:
        return None
    for filename, url in wheels:
        if "py3-none-any" in filename:
            return url
    return wheels[0][1]


def _run_pip(args: list, timeout: float) -> tuple:
    """Run ``python -m pip <args>`` and return (ok, message)
    from the tail of its output."""
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pip", *args],
            capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, "The pip upgrade timed out."
    except Exception as exc:
        return False, str(exc)
    output = (proc.stdout or "") + (proc.stderr or "")
    tail = output.strip().splitlines()[-5:]
    if proc.returncode == 0:
        return True, "\n".join(tail) or "yt-dlp updated."
    return False, "\n".join(tail) or "pip failed with no message."


def _pip_upgrade_ytdlp(timeout: float) -> tuple:
    """Upgrade yt-dlp straight from PyPI (the pre-progress
    behaviour, kept for no-callback callers and as a fallback
    when the wheel URL cannot be determined)."""
    return _run_pip(["install", "--upgrade", "yt-dlp"], timeout)


def update_ytdlp_pip(timeout: float = 300.0, progress_cb=None) -> tuple:
    """Upgrade yt-dlp with pip. Returns (ok, message). Runs in a
    worker thread, never on the GUI thread.

    When ``progress_cb`` is given, the latest wheel is downloaded
    from PyPI first and pip installs the local file;
    ``progress_cb(downloaded_bytes, total_bytes_or_None, phase)``
    is called with phase "downloading" while the wheel comes down
    and "installing" while pip runs. The downloaded wheel is
    deleted afterwards whether the install succeeds or fails, so
    no half-downloaded file is ever left behind. Without a
    callback the previous behaviour is kept: pip upgrades yt-dlp
    directly from PyPI.

    Source runs only: in the frozen (installed) app pip cannot
    replace the bundled yt-dlp, so this returns (False, ...)
    without running pip at all."""
    if is_frozen():
        return (False,
                "yt-dlp is bundled with Cut2Clip and cannot be updated "
                "with pip; yt-dlp updates ship with the next Cut2Clip "
                "release.")
    if progress_cb is None:
        return _pip_upgrade_ytdlp(timeout)
    wheel_url = latest_ytdlp_wheel_url()
    if wheel_url is None:
        # PyPI metadata unreachable: still try the plain upgrade.
        progress_cb(0, None, "installing")
        return _pip_upgrade_ytdlp(timeout)
    wheel_path = None
    try:
        fd, wheel_path = tempfile.mkstemp(suffix=".whl",
                                          prefix="cut2clip-ytdlp-")
        os.close(fd)

        def _download_progress(downloaded, total):
            progress_cb(downloaded, total, "downloading")

        try:
            download_file(wheel_url, wheel_path,
                          progress_cb=_download_progress)
        except Exception as exc:
            return False, f"Could not download the yt-dlp update: {exc}"
        progress_cb(0, None, "installing")
        return _run_pip(["install", wheel_path], timeout)
    finally:
        if wheel_path:
            try:
                os.unlink(wheel_path)
            except OSError:
                pass


# ------------------------------------------------------------- Cut2Clip app


def installer_asset_name(version: str) -> str:
    """The release asset for a Cut2Clip version."""
    return f"Cut2Clip-Setup-{version}.exe"


def latest_cut2clip_release(timeout: float = 10.0) -> dict | None:
    """The latest public GitHub release, or None if unreachable or
    malformed. No auth needed for this endpoint."""
    data = _fetch_json(GITHUB_LATEST_RELEASE_URL, timeout)
    if not data or not isinstance(data, dict):
        return None
    tag = data.get("tag_name")
    if not tag:
        return None
    assets = {}
    for asset in data.get("assets") or []:
        name = asset.get("name")
        url = asset.get("browser_download_url")
        if name and url:
            assets[name] = url
    return {
        "tag": tag,
        "version": str(tag).lstrip("vV"),
        "name": data.get("name") or tag,
        "notes": data.get("body") or "",
        "assets": assets,
    }


def check_cut2clip_update(current_version: str,
                          timeout: float = 10.0) -> dict | None:
    """Check for a newer Cut2Clip release. Returns None when the
    check itself failed (no network); otherwise a dict with
    "available" (bool) plus the release details."""
    release = latest_cut2clip_release(timeout)
    if release is None:
        return None
    release["available"] = is_newer(release["version"], current_version)
    return release


def download_file(url: str, dest_path: str, progress_cb=None,
                  timeout: float = 30.0) -> str:
    """Download a URL to ``dest_path`` in chunks, calling
    ``progress_cb(downloaded_bytes, total_bytes_or_None)`` as it
    goes. Returns the destination path; raises on failure.

    The bytes go to a temp file in the same directory and are
    renamed into place only on success, so a failed or
    interrupted download never leaves a partial file at
    ``dest_path`` (an existing file there is only replaced by a
    complete download)."""
    request = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    downloaded = 0
    dest_dir = os.path.dirname(os.path.abspath(dest_path))
    fd, tmp_path = tempfile.mkstemp(prefix=".cut2clip-download-",
                                    dir=dest_dir)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            total = resp.headers.get("Content-Length")
            total = int(total) if total else None
            with os.fdopen(fd, "wb") as out:
                fd = None  # owned by the file object now
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
                    downloaded += len(chunk)
                    if progress_cb is not None:
                        progress_cb(downloaded, total)
        os.replace(tmp_path, dest_path)
    except Exception:
        # Close the temp file BEFORE unlinking it: on Windows an
        # open file cannot be deleted, so unlinking first leaves
        # the partial temp file behind (the PermissionError was
        # swallowed by the OSError handler below). On Linux the
        # order never mattered, which is why this only failed
        # on the Windows CI runner.
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
            fd = None
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
    return dest_path
