"""Update checks: yt-dlp (via PyPI) and Cut2Clip itself (via the
public GitHub releases API).

Pure functions only — no Qt in this module, so the logic is
unit-testable without a GUI. Every network call has a short
timeout and returns None on any failure: no network must never
crash the app or pop up a dialog.
"""

from __future__ import annotations

import ast
import hashlib
import importlib
import importlib.util
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile

PYPI_YTDLP_URL = "https://pypi.org/pypi/yt-dlp/json"
GITHUB_LATEST_RELEASE_URL = (
    "https://api.github.com/repos/khan-rayhan/cut2clip/releases/latest"
)
_USER_AGENT = "Cut2Clip"

# Installer downloads may only come from GitHub: the release URL
# itself is on github.com and redirects to GitHub's asset CDN.
# Anything else means the release metadata was tampered with or
# is malformed, and the file must never be launched.
INSTALLER_ALLOWED_HOSTS = frozenset({
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
})
# The v1.0.5 installer is ~278 MB; 1 GiB leaves generous room for
# growth while still refusing an unbounded/hostile download.
MAX_INSTALLER_BYTES = 1024 * 1024 * 1024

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
#
# Direct yt-dlp updates (Rayhan, 2026-12-16): a yt-dlp fix must not
# wait for the next Cut2Clip release. The frozen app downloads the
# yt-dlp wheel from PyPI, verifies it against the SHA-256 PyPI
# publishes, and installs the pure-Python package into the user
# data dir. At startup (and right after an update) that copy is
# loaded in preference to the bundled one when it is newer; a
# broken copy is quarantined and the bundled one takes over again,
# so a bad update can never brick downloads. Source runs keep the
# pip path.

PYPI_ALLOWED_HOSTS = frozenset({"pypi.org", "files.pythonhosted.org"})
# The yt-dlp wheel is a few MB; 64 MiB refuses a hostile/bloated
# download while leaving years of growth room.
MAX_YTDLP_WHEEL_BYTES = 64 * 1024 * 1024
MAX_YTDLP_UNPACKED_BYTES = 128 * 1024 * 1024

_bundled_ytdlp_version: str | None = None
_active_override_version: str | None = None


def user_data_dir() -> pathlib.Path:
    """Per-user Cut2Clip data dir (not created until needed).

    ``$CUT2CLIP_DATA_DIR`` overrides (tests); otherwise
    ``%LOCALAPPDATA%\\Cut2Clip`` on Windows,
    ``~/Library/Application Support/Cut2Clip`` on macOS and
    ``$XDG_DATA_HOME/cut2clip`` (or ``~/.local/share/cut2clip``)
    elsewhere."""
    override = os.environ.get("CUT2CLIP_DATA_DIR")
    if override:
        return pathlib.Path(override)
    if sys.platform.startswith("win"):
        base = os.environ.get("LOCALAPPDATA") or str(
            pathlib.Path.home() / "AppData" / "Local")
        return pathlib.Path(base) / "Cut2Clip"
    if sys.platform == "darwin":
        return (pathlib.Path.home() / "Library"
                / "Application Support" / "Cut2Clip")
    base = os.environ.get("XDG_DATA_HOME") or str(
        pathlib.Path.home() / ".local" / "share")
    return pathlib.Path(base) / "cut2clip"


def ytdlp_override_dir() -> pathlib.Path:
    """Where a directly-updated yt-dlp lives:
    ``<data dir>/yt-dlp/`` holding ``yt_dlp/`` + ``current.json``."""
    return user_data_dir() / "yt-dlp"


def _override_marker() -> dict | None:
    try:
        data = json.loads(
            (ytdlp_override_dir() / "current.json")
            .read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict) or not data.get("version"):
        return None
    if not (ytdlp_override_dir() / "yt_dlp" / "__init__.py").is_file():
        return None
    return data


def _bundled_version() -> str | None:
    """Version of the yt-dlp shipped with the app / installed in
    the source environment, captured before any override loads."""
    global _bundled_ytdlp_version
    if _bundled_ytdlp_version:
        return _bundled_ytdlp_version
    if _active_override_version:
        return None
    try:
        from yt_dlp.version import __version__
    except Exception:
        return None
    _bundled_ytdlp_version = __version__ or None
    return _bundled_ytdlp_version


def _purge_ytdlp_modules() -> None:
    for name in [n for n in sys.modules
                 if n == "yt_dlp" or n.startswith("yt_dlp.")]:
        del sys.modules[name]


def _load_ytdlp_from(override_dir: pathlib.Path,
                     expected_version: str) -> None:
    """Load ``yt_dlp`` from *override_dir* explicitly, bypassing
    sys.path / PyInstaller's frozen importer (which would
    otherwise keep serving the bundled copy). Raises on any
    failure, leaving no half-loaded module behind."""
    pkg_dir = override_dir / "yt_dlp"
    spec = importlib.util.spec_from_file_location(
        "yt_dlp", pkg_dir / "__init__.py",
        submodule_search_locations=[str(pkg_dir)])
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load yt_dlp from {pkg_dir}")
    module = importlib.util.module_from_spec(spec)
    _purge_ytdlp_modules()
    sys.modules["yt_dlp"] = module
    try:
        spec.loader.exec_module(module)
        version_mod = importlib.import_module("yt_dlp.version")
        loaded = getattr(version_mod, "__version__", None)
        if loaded != expected_version:
            raise ImportError(
                f"yt-dlp override reports {loaded!r}, "
                f"expected {expected_version!r}")
        if not hasattr(module, "YoutubeDL"):
            raise ImportError("yt-dlp override has no YoutubeDL")
    except Exception:
        _purge_ytdlp_modules()
        raise


def _reload_bundled_ytdlp() -> None:
    _purge_ytdlp_modules()
    try:
        importlib.import_module("yt_dlp.version")
    except Exception:
        pass


def activate_ytdlp_override() -> bool:
    """Load the directly-updated yt-dlp when it is newer than the
    bundled one. Idempotent; safe to call before every use.
    A broken override is quarantined and the bundled copy used."""
    global _active_override_version
    if _active_override_version:
        return True
    marker = _override_marker()
    if not marker:
        return False
    version = str(marker["version"])
    bundled = _bundled_version()
    if bundled and not is_newer(version, bundled):
        # The app was upgraded past the override; bundled wins.
        return False
    try:
        _load_ytdlp_from(ytdlp_override_dir(), version)
    except Exception:
        _active_override_version = None
        _reload_bundled_ytdlp()
        broken = ytdlp_override_dir().with_name(
            f"yt-dlp.broken-{version}")
        try:
            if broken.exists():
                shutil.rmtree(broken, ignore_errors=True)
            os.replace(ytdlp_override_dir(), broken)
        except OSError:
            pass
        return False
    _active_override_version = version
    return True


def installed_ytdlp_version() -> str | None:
    """The yt-dlp version that will actually run: the direct
    update when active, else the bundled/installed one."""
    if activate_ytdlp_override() and _active_override_version:
        return _active_override_version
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
    source, "direct" when frozen (verified wheel from PyPI into
    the user data dir — no waiting for a Cut2Clip release)."""
    return "direct" if is_frozen() else "pip"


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
    without running pip at all — the frozen app uses
    :func:`update_ytdlp_direct` instead."""
    if is_frozen():
        return (False,
                "yt-dlp is bundled with Cut2Clip and cannot be updated "
                "with pip; use the direct yt-dlp update instead.")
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
            download_file(
                wheel_url, wheel_path,
                progress_cb=_download_progress,
                allowed_hosts=frozenset(
                    {"pypi.org", "files.pythonhosted.org"}),
                max_bytes=64 * 1024 * 1024)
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


def latest_ytdlp_release(timeout: float = 10.0) -> dict | None:
    """Latest yt-dlp wheel on PyPI with its published SHA-256.

    Returns {version, url, filename, sha256, size} or None.
    A wheel without a SHA-256 digest, or not on a PyPI host over
    https, is refused: unverified code is never installed."""
    data = _fetch_json(PYPI_YTDLP_URL, timeout)
    if not data or not isinstance(data, dict):
        return None
    try:
        version = str(data["info"]["version"])
    except (KeyError, TypeError):
        return None
    wheels = []
    for entry in data.get("urls") or []:
        if not isinstance(entry, dict):
            continue
        if entry.get("packagetype") != "bdist_wheel":
            continue
        filename = entry.get("filename") or ""
        if entry.get("url") and filename.endswith(".whl"):
            wheels.append(entry)
    if not wheels:
        return None
    entry = next(
        (e for e in wheels if "py3-none-any" in e["filename"]),
        wheels[0])
    sha256 = ((entry.get("digests") or {}).get("sha256") or "")
    if not re.fullmatch(r"[0-9a-fA-F]{64}", str(sha256)):
        return None
    try:
        _validate_download_url(entry["url"], PYPI_ALLOWED_HOSTS)
    except ValueError:
        return None
    size = entry.get("size")
    return {
        "version": version,
        "url": entry["url"],
        "filename": entry["filename"],
        "sha256": str(sha256).lower(),
        "size": size if isinstance(size, int) else None,
    }


def _wheel_version(version_py: pathlib.Path) -> str | None:
    """Parse ``__version__`` from yt_dlp/version.py without
    executing it (the wheel is verified, but parsing is free)."""
    try:
        tree = ast.parse(version_py.read_text(encoding="utf-8"))
    except Exception:
        return None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "__version__"
                for t in node.targets):
            if isinstance(node.value, ast.Constant) and isinstance(
                    node.value.value, str):
                return node.value.value
    return None


def extract_ytdlp_wheel(wheel_path: str, dest_dir: str) -> str:
    """Extract only the ``yt_dlp/`` package from a wheel into
    *dest_dir* and return its version.

    Zip-slip safe: absolute paths, ``..`` parts and symlinks are
    refused, entries outside ``yt_dlp/`` are skipped, and the
    unpacked size is capped. Raises ValueError on anything
    malformed; a partial extraction is removed."""
    dest = pathlib.Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    total = 0
    try:
        with zipfile.ZipFile(wheel_path) as zf:
            infos = zf.infolist()
            if len(infos) > 10000:
                raise ValueError("yt-dlp wheel has too many files.")
            for info in infos:
                name = info.filename.replace("\\", "/")
                parts = [p for p in name.split("/") if p not in ("", ".")]
                if ".." in parts or name.startswith("/") \
                        or re.match(r"^[A-Za-z]:", name):
                    raise ValueError(
                        f"Unsafe path in yt-dlp wheel: {info.filename!r}")
                if not parts or parts[0] != "yt_dlp":
                    continue
                mode = (info.external_attr >> 16) & 0o170000
                if mode == 0o120000:
                    raise ValueError(
                        f"Symlink in yt-dlp wheel: {info.filename!r}")
                if info.is_dir():
                    continue
                total += info.file_size
                if total > MAX_YTDLP_UNPACKED_BYTES:
                    raise ValueError("yt-dlp wheel unpacks too large.")
                target = dest.joinpath(*parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out, 256 * 1024)
    except Exception:
        shutil.rmtree(dest, ignore_errors=True)
        raise
    if not (dest / "yt_dlp" / "__init__.py").is_file():
        shutil.rmtree(dest, ignore_errors=True)
        raise ValueError("yt-dlp wheel has no yt_dlp package.")
    version = _wheel_version(dest / "yt_dlp" / "version.py")
    if not version:
        shutil.rmtree(dest, ignore_errors=True)
        raise ValueError("yt-dlp wheel has no readable version.")
    return version


def install_ytdlp_wheel(wheel_path: str, expected_version: str,
                        sha256: str | None = None,
                        activate: bool = True) -> tuple:
    """Install a verified yt-dlp wheel into the override dir.

    Extracts to staging, swaps it into place atomically (the old
    copy is kept as backup until the new one loads), writes the
    version marker, and hot-loads it. Any failure restores the
    previous copy (or the bundled one) — rollback, never a
    half-installed yt-dlp. Returns (ok, message)."""
    global _active_override_version
    _bundled_version()  # capture before any override load
    parent = user_data_dir()
    parent.mkdir(parents=True, exist_ok=True)
    staging = pathlib.Path(tempfile.mkdtemp(
        prefix=".yt-dlp-staging-", dir=parent))
    backup = None
    try:
        version = extract_ytdlp_wheel(wheel_path, str(staging))
        if version != expected_version:
            return (False,
                    f"yt-dlp wheel is {version}, expected "
                    f"{expected_version}; not installing.")
        (staging / "current.json").write_text(json.dumps({
            "version": version,
            "sha256": sha256,
            "source": "pypi",
        }), encoding="utf-8")
        target = ytdlp_override_dir()
        if target.exists():
            backup = pathlib.Path(tempfile.mkdtemp(
                prefix=".yt-dlp-backup-", dir=parent))
            backup.rmdir()
            os.replace(target, backup)
        try:
            os.replace(staging, target)
            staging = None
            if activate:
                _load_ytdlp_from(target, version)
                _active_override_version = version
        except Exception as exc:
            # Roll back: drop the broken copy, restore the old.
            _active_override_version = None
            shutil.rmtree(target, ignore_errors=True)
            if backup is not None and backup.exists():
                os.replace(backup, target)
                backup = None
                marker = _override_marker()
                if marker:
                    try:
                        _load_ytdlp_from(
                            target, str(marker["version"]))
                        _active_override_version = str(
                            marker["version"])
                    except Exception:
                        _active_override_version = None
                        _reload_bundled_ytdlp()
                else:
                    _reload_bundled_ytdlp()
            else:
                _reload_bundled_ytdlp()
            return (False,
                    f"yt-dlp {version} did not load ({exc}); "
                    "kept the previous version.")
        if backup is not None:
            shutil.rmtree(backup, ignore_errors=True)
        return True, f"yt-dlp updated to {version}."
    except Exception as exc:
        return False, f"Could not install yt-dlp update: {exc}"
    finally:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)


def update_ytdlp_direct(timeout: float = 300.0,
                        progress_cb=None) -> tuple:
    """Update yt-dlp directly from PyPI (frozen app path).

    Checks PyPI, downloads the wheel with MB progress, verifies
    size + SHA-256 against PyPI's published digest, installs it
    into the user data dir and hot-loads it. No Cut2Clip release
    needed. Returns (ok, message)."""
    release = latest_ytdlp_release()
    if release is None:
        return (False,
                "Could not reach PyPI, or PyPI published no "
                "verified yt-dlp wheel.")
    current = installed_ytdlp_version()
    if current and not is_newer(release["version"], current):
        return True, f"yt-dlp is up to date ({current})."
    parent = user_data_dir()
    parent.mkdir(parents=True, exist_ok=True)
    fd, wheel_path = tempfile.mkstemp(
        suffix=".whl", prefix=".yt-dlp-wheel-", dir=parent)
    os.close(fd)
    try:
        def _download_progress(downloaded, total):
            if progress_cb is not None:
                progress_cb(downloaded, total, "downloading")

        try:
            download_file(
                release["url"], wheel_path,
                progress_cb=_download_progress,
                allowed_hosts=PYPI_ALLOWED_HOSTS,
                max_bytes=MAX_YTDLP_WHEEL_BYTES,
                expected_sha256=release["sha256"],
                expected_size=release["size"])
        except Exception as exc:
            return False, f"Could not download the yt-dlp update: {exc}"
        if progress_cb is not None:
            progress_cb(0, None, "installing")
        return install_ytdlp_wheel(
            wheel_path, release["version"], sha256=release["sha256"])
    finally:
        try:
            os.unlink(wheel_path)
        except OSError:
            pass


def update_ytdlp(timeout: float = 300.0, progress_cb=None) -> tuple:
    """Update yt-dlp the way this run allows: direct verified
    wheel when frozen, pip from source."""
    if is_frozen():
        return update_ytdlp_direct(timeout, progress_cb)
    return update_ytdlp_pip(timeout, progress_cb)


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
    asset_digests = {}
    asset_sizes = {}
    for asset in data.get("assets") or []:
        if not isinstance(asset, dict):
            continue
        name = asset.get("name")
        url = asset.get("browser_download_url")
        if name and url:
            assets[name] = url
            # GitHub reports "sha256:<hex>" for release assets;
            # when present the installer download is verified
            # against it before it can be launched.
            if asset.get("digest"):
                asset_digests[name] = str(asset["digest"])
            if isinstance(asset.get("size"), int):
                asset_sizes[name] = asset["size"]
    return {
        "tag": tag,
        "version": str(tag).lstrip("vV"),
        "name": data.get("name") or tag,
        "notes": data.get("body") or "",
        "assets": assets,
        "asset_digests": asset_digests,
        "asset_sizes": asset_sizes,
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


def _validate_download_url(url: str, allowed_hosts) -> None:
    """Refuse anything but https, and (when given) hosts outside
    the allowlist. Checked before any request is made."""
    parsed = urllib.parse.urlparse(url or "")
    if parsed.scheme != "https":
        raise ValueError(
            f"Refusing non-https download URL: {url!r}")
    host = (parsed.hostname or "").lower()
    if allowed_hosts is not None and host not in allowed_hosts:
        raise ValueError(
            f"Refusing download from untrusted host {host!r}")


def download_file(url: str, dest_path: str, progress_cb=None,
                  timeout: float = 30.0, *,
                  allowed_hosts=None, max_bytes: int | None = None,
                  expected_sha256: str | None = None,
                  expected_size: int | None = None) -> str:
    """Download a URL to ``dest_path`` in chunks, calling
    ``progress_cb(downloaded_bytes, total_bytes_or_None)`` as it
    goes. Returns the destination path; raises on failure.

    The bytes go to a temp file in the same directory and are
    renamed into place only on success, so a failed or
    interrupted download never leaves a partial file at
    ``dest_path`` (an existing file there is only replaced by a
    complete download).

    Integrity (ECC audit, 2026-12-13): only https URLs are
    accepted; when ``allowed_hosts`` is given the initial host
    and the final host after redirects must both be in it;
    ``max_bytes`` caps the download (checked against
    Content-Length and again while streaming); an empty file is
    a failure; and when ``expected_sha256`` (hex, optionally
    "sha256:"-prefixed, as the GitHub release API reports it) or
    ``expected_size`` is known, the download must match it
    exactly or it is deleted and never renamed into place."""
    _validate_download_url(url, allowed_hosts)
    expected_digest = None
    if expected_sha256:
        expected_digest = str(expected_sha256).strip().lower()
        if expected_digest.startswith("sha256:"):
            expected_digest = expected_digest[len("sha256:"):]
    request = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    downloaded = 0
    hasher = hashlib.sha256() if expected_digest else None
    dest_dir = os.path.dirname(os.path.abspath(dest_path))
    fd, tmp_path = tempfile.mkstemp(prefix=".cut2clip-download-",
                                    dir=dest_dir)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            # Redirects were followed by urllib; the host that
            # actually served the bytes must be trusted too.
            geturl = getattr(resp, "geturl", None)
            if allowed_hosts is not None and callable(geturl):
                _validate_download_url(geturl(), allowed_hosts)
            total = resp.headers.get("Content-Length")
            try:
                total = int(total) if total else None
            except (TypeError, ValueError):
                total = None
            if max_bytes is not None and total is not None \
                    and total > max_bytes:
                raise ValueError(
                    f"Download too large: {total} bytes "
                    f"(limit {max_bytes})")
            if expected_size is not None and total is not None \
                    and total != expected_size:
                raise ValueError(
                    f"Download size mismatch: server reports "
                    f"{total} bytes, expected {expected_size}")
            with os.fdopen(fd, "wb") as out:
                fd = None  # owned by the file object now
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    downloaded += len(chunk)
                    if max_bytes is not None \
                            and downloaded > max_bytes:
                        raise ValueError(
                            f"Download too large: over "
                            f"{max_bytes} bytes")
                    if hasher is not None:
                        hasher.update(chunk)
                    out.write(chunk)
                    if progress_cb is not None:
                        progress_cb(downloaded, total)
        if downloaded == 0:
            raise ValueError("Downloaded file is empty.")
        if expected_size is not None and downloaded != expected_size:
            raise ValueError(
                f"Download size mismatch: got {downloaded} bytes, "
                f"expected {expected_size}")
        if hasher is not None \
                and hasher.hexdigest().lower() != expected_digest:
            raise ValueError(
                "Downloaded file failed its SHA-256 check; "
                "refusing to keep it.")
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
