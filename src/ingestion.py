"""Ingestion: probe a URL with yt-dlp and return structured metadata.

Uses the yt_dlp Python API (no subprocess, no binary path juggling).
Verified 2026-11-18 against a real YouTube pre-recorded video: the info dict carries
``heatmap`` as a list of ``{"start_time", "end_time", "value"}`` with
value normalised 0..1, plus ``is_live`` and ``duration``.
"""

from __future__ import annotations

import dataclasses
import os

from . import updates
from .performance import ffmpeg_timeout, run_ffmpeg


def _yt_dlp():
    """The yt_dlp module to use: a directly-updated copy from
    the user data dir when one is installed and newer than the
    bundled one, else the bundled/installed package. Imported
    lazily so the override can be activated before first use —
    and so an in-app yt-dlp update takes effect without a
    restart."""
    updates.activate_ytdlp_override()
    import yt_dlp
    return yt_dlp


class IngestionError(Exception):
    """Raised when a URL cannot be probed (bad link, private, removed)."""


class DownloadCancelled(Exception):
    """Raised by a progress callback to cancel a download/clip job
    cooperatively. Never wrapped into IngestionError, so callers
    can tell a user cancel from a failure."""


# Video files the app accepts for local upload (step 1 of the v2 flow).
VIDEO_EXTENSIONS = frozenset(
    {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"})


def is_local_video(path: str) -> bool:
    """True when *path* is an existing local video file (not a URL)."""
    if not path or not isinstance(path, str):
        return False
    if "://" in path:
        # A file:// URL counts: strip the scheme and check the file.
        if path.startswith("file://"):
            path = path[7:]
        else:
            return False
    return (os.path.isfile(path)
            and os.path.splitext(path)[1].lower() in VIDEO_EXTENSIONS)


def local_path_from(text: str) -> str:
    """Normalise a dropped/pasted local path (strips file://)."""
    if text.startswith("file://"):
        return text[7:]
    return text


def has_audio_stream(path: str) -> bool:
    """True when *path* has at least one audio stream (ffprobe)."""
    import subprocess
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries",
             "stream=codec_type", "-of", "csv=p=0", path],
            capture_output=True, text=True, timeout=30)
        return "audio" in out.stdout.splitlines()
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return False


@dataclasses.dataclass
class HeatPoint:
    start_time: float
    end_time: float
    value: float


@dataclasses.dataclass
class VideoInfo:
    url: str
    title: str | None
    duration: float | None  # seconds; None for an open-ended live stream
    is_live: bool
    heatmap: list[HeatPoint]
    # subtitle track urls by language code, e.g. {"en": "https://...json3"}
    auto_caption_urls: dict[str, str]

    @property
    def has_heatmap(self) -> bool:
        return len(self.heatmap) > 0


def _parse_heatmap(raw) -> list[HeatPoint]:
    points: list[HeatPoint] = []
    if not isinstance(raw, list):
        return points
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        try:
            points.append(
                HeatPoint(
                    start_time=float(entry["start_time"]),
                    end_time=float(entry["end_time"]),
                    value=float(entry["value"]),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    points.sort(key=lambda p: p.start_time)
    return points


def _caption_urls(info: dict) -> dict[str, str]:
    """Prefer automatic captions in json3 form (has word timings)."""
    urls: dict[str, str] = {}
    for key in ("automatic_captions", "subtitles"):
        tracks = info.get(key) or {}
        for lang, formats in tracks.items():
            if lang in urls:
                continue
            for fmt in formats or []:
                if fmt.get("ext") == "json3" and fmt.get("url"):
                    urls[lang] = fmt["url"]
                    break
    return urls


def _extract(url: str, opts: dict, download: bool):
    """Run yt-dlp once. On a certificate error, retry once with the OS
    certificate store (``compat_opts={'no-certifi'}``) — verification
    stays ON. yt-dlp loads certifi's bundled store by default, which
    lacks a corporate/MITM proxy CA that the OS store (where such a CA
    is installed) does have. If that also fails, fail loudly:
    disabling verification only happens when the user explicitly opts
    in with CUT2CLIP_ALLOW_INSECURE_YTDLP=1."""
    try:
        with _yt_dlp().YoutubeDL(opts) as ydl:
            return ydl.extract_info(url, download=download)
    except Exception as exc:
        msg = str(exc)
        if "CERTIFICATE_VERIFY_FAILED" not in msg and "certificate verify failed" not in msg:
            raise
        import sys
        retry_opts = {
            **opts,
            "compat_opts": {*opts.get("compat_opts", set()), "no-certifi"},
        }
        print("WARNING: certificate check failed - retrying against the "
              "OS certificate store (verification stays on).",
              file=sys.stderr)
        try:
            with _yt_dlp().YoutubeDL(retry_opts) as ydl:
                return ydl.extract_info(url, download=download)
        except Exception as exc2:
            if "CERTIFICATE_VERIFY_FAILED" not in str(exc2) and "certificate verify failed" not in str(exc2):
                raise  # a different failure on retry: surface it as-is
            if os.environ.get("CUT2CLIP_ALLOW_INSECURE_YTDLP") == "1":
                print("WARNING: CUT2CLIP_ALLOW_INSECURE_YTDLP=1 - retrying with "
                      "certificate verification OFF. This is insecure.",
                      file=sys.stderr)
                with _yt_dlp().YoutubeDL({**opts, "nocheckcertificate": True}) as ydl:
                    return ydl.extract_info(url, download=download)
            print("ERROR: certificate verification failed even with the "
                  "OS certificate store. Install your network's proxy CA "
                  "in the OS store (or set SSL_CERT_FILE to a bundle "
                  "that contains it), or (insecure, last resort only) set "
                  "CUT2CLIP_ALLOW_INSECURE_YTDLP=1.",
                  file=sys.stderr)
            raise

def probe(url: str) -> VideoInfo:
    """Probe *url* without downloading. Raises IngestionError on failure."""
    opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
    }
    try:
        info = _extract(url, opts, download=False)
    except Exception as exc:  # yt-dlp raises DownloadError and friends
        raise IngestionError(f"Could not probe URL {url!r}: {exc}") from exc
    if not isinstance(info, dict):
        raise IngestionError(f"Could not probe URL {url!r}: empty result")
    duration = info.get("duration")
    return VideoInfo(
        url=info.get("webpage_url") or url,
        title=info.get("title"),
        duration=float(duration) if duration is not None else None,
        is_live=bool(info.get("is_live")),
        heatmap=_parse_heatmap(info.get("heatmap")),
        auto_caption_urls=_caption_urls(info),
    )


def probe_local(path: str) -> VideoInfo:
    """Probe a local video file: duration via ffprobe, no heatmap.

    Local files have no Most Replayed data, so highlight detection
    falls back to the audio-energy path (see highlights)."""
    path = local_path_from(path)
    if not os.path.isfile(path):
        raise IngestionError(f"Local file not found: {path!r}")
    if os.path.splitext(path)[1].lower() not in VIDEO_EXTENSIONS:
        raise IngestionError(
            f"Not a video file: {path!r} "
            f"(accepted: {', '.join(sorted(VIDEO_EXTENSIONS))})")
    duration = _media_duration(path)
    if duration is None:
        raise IngestionError(f"Could not read duration of {path!r}")
    title = os.path.splitext(os.path.basename(path))[0] or path
    return VideoInfo(url=path, title=title, duration=duration,
                     is_live=False, heatmap=[], auto_caption_urls={})


def extract_section_local(path: str, start: float, end: float,
                          out_path: str, cancel_cb=None) -> str:
    """Cut the ``[start, end]`` seconds of a local file to *out_path*.

    Unlike the URL path (yt-dlp cuts on keyframes it forces), a plain
    stream copy starts at the keyframe before ``start``, so the clip
    would run long. This re-encodes the section instead (one fast
    pass, ultrafast preset) so the window is exactly 40 seconds,
    matching the URL flow. The pipeline re-encodes again when it
    reframes, so the extra pass costs time, not correctness."""
    import subprocess
    duration = max(0.0, end - start)
    cmd = ["ffmpeg", "-y", "-v", "error",
           "-ss", f"{start:.3f}", "-i", local_path_from(path),
           "-t", f"{duration:.3f}",
           "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18",
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart",
           out_path]
    try:
        result = run_ffmpeg(cmd, timeout=ffmpeg_timeout(duration),
                            label="ffmpeg section cut",
                            cancel_cb=cancel_cb)
    except RuntimeError as exc:
        raise IngestionError(
            f"Could not cut {start:.0f}-{end:.0f}s of {path!r}: "
            f"{exc}") from exc
    if result.returncode != 0:
        raise IngestionError(
            f"Could not cut {start:.0f}-{end:.0f}s of {path!r}: "
            f"{result.stderr[-300:]}")
    if not os.path.exists(out_path) or os.path.getsize(out_path) == 0:
        raise IngestionError(
            f"Cut of {start:.0f}-{end:.0f}s of {path!r} produced no file.")
    return out_path


def fetch_comments(url: str, max_comments: int = 100) -> list[dict]:
    """Fetch up to *max_comments* comments with yt-dlp (no API key).

    Returns the raw comment dicts (each has at least ``text``).
    Raises IngestionError when comments are disabled or unavailable;
    callers fall back to the other highlight signals. The cap is
    enforced two ways: yt-dlp's ``max_comments`` extractor argument
    (``youtube:max_comments``) stops the pagination, and the result
    is truncated again here in case the extractor ignores it.
    """
    opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
        "getcomments": True,
        "extractor_args": {"youtube": {"max_comments": [str(max_comments)]}},
    }
    try:
        info = _extract(url, opts, download=False)
    except Exception as exc:
        raise IngestionError(f"Could not fetch comments for {url!r}: {exc}") from exc
    if not isinstance(info, dict):
        raise IngestionError(f"Could not fetch comments for {url!r}: empty result")
    comments = info.get("comments") or []
    return [c for c in comments if isinstance(c, dict)][:max_comments]


def fetch_comment_points(url: str, duration: float):
    """Best-effort comment-density signal for a URL.

    Returns (points, comment count); (None, 0) when comments are
    disabled or unavailable, so the caller falls back to the
    heatmap alone. (The highlights import is lazy: highlights
    imports this module, so a top-level import would be circular.)"""
    from .highlights import comment_density_points

    try:
        comments = fetch_comments(url)
    except Exception:
        return None, 0
    texts = [c.get("text") or "" for c in comments]
    points = comment_density_points(texts, duration)
    if not any(p.value > 0 for p in points):
        return None, len(comments)  # comments exist but name no moment
    return points, len(comments)


def audio_stream_source(url: str) -> tuple[str, dict]:
    """Direct audio URL plus the HTTP headers it needs, without
    downloading anything. ffmpeg reads it as a stream and the audio
    never touches the disk (see highlights.audio_energy_series)."""
    opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "format": "bestaudio/best",
        "noplaylist": True,
    }
    try:
        info = _extract(url, opts, download=False)
    except Exception as exc:
        raise IngestionError(f"Could not open audio for {url!r}: {exc}") from exc
    media_url = info.get("url") if isinstance(info, dict) else None
    if not media_url:
        raise IngestionError(f"No streamable audio URL for {url!r}")
    return media_url, dict(info.get("http_headers") or {})


# A section download longer than the request by more than this means the
# format could not be cut, so the whole video came down. Treated as a failure.
MAX_OVERSHOOT_S = 10.0


def _media_duration(path: str) -> float | None:
    """Duration in seconds via ffprobe, or None when it cannot be read."""
    import subprocess
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", path],
            capture_output=True, text=True, timeout=30).stdout.strip()
        return float(out) if out else None
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None


def _fmt_clock(seconds: float) -> str:
    seconds = max(0, int(seconds))
    h, r = divmod(seconds, 3600)
    m, s = divmod(r, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def download_section(url: str, start: float, end: float,
                     out_path: str,
                     progress_cb=None) -> str:
    """Download the ``[start, end]`` seconds of a video, video and
    audio merged into one MP4. Used by the GUI to fetch one highlight
    window before processing it.

    ``progress_cb`` (optional) is called as ``progress_cb(frac, label)``
    during the download, where ``frac`` is 0-1 of the section (or None
    when yt-dlp does not know the total size yet) and ``label`` names
    the downloaded megabytes. Without it the GUI bar sits frozen at
    the download's start for the whole download, which reads as a
    dead app on a slow connection."""
    # 1080p, H.264 preferred, with a fallback chain: the generic
    # "bv*+ba/b" picks VP9 webm video, whose download stalls on
    # some proxies, and an uncapped "bv*[ext=mp4]" picks the 229 MB
    # 4K AV1 file. Preferring avc1 (H.264) keeps the merge clean,
    # and a 40-second 1080p section is only about 30-60 MB, so
    # the download size is not a concern.
    #
    # Audio MUST be ba[ext=m4a]: plain "ba" picks Opus/Vorbis,
    # which cannot go into an MP4, so yt-dlp switches the output
    # to MKV ("section.mp4.mkv") and the expected file never
    # appears. Some uploads expose no MP4 streams at all, though;
    # select the best combined stream as a final fallback and ask
    # yt-dlp/FFmpeg to remux it to MP4 when possible.
    #
    # NOTE: the section is passed as a "download_ranges" CALLBACK,
    # not as the CLI's "--download-sections" strings. The Python
    # API wants (info_dict, ydl) -> [{"start_time", "end_time"}].
    # Passing the CLI string form (or a "download_sections" key)
    # is silently ignored and downloads the whole video.
    def _hook(d: dict) -> None:
        if progress_cb is None:
            return
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            downloaded = d.get("downloaded_bytes") or 0
            mb = downloaded / 1_000_000
            if total:
                progress_cb(downloaded / total,
                            f"Downloading… {mb:.1f} MB")
            else:
                progress_cb(None, f"Downloading… {mb:.1f} MB")
        elif d.get("status") == "finished":
            progress_cb(1.0, "Downloaded")
    opts = {
        "quiet": True,
        "no_warnings": True,
        "format": "bv*[height<=1080][vcodec^=avc1]+ba[ext=m4a]/bv*[height<=1080]+ba[ext=m4a]/b[height<=1080][ext=mp4]/b[height<=1080]/b",
        "merge_output_format": "mp4",
        "postprocessors": [{
            "key": "FFmpegVideoRemuxer",
            "preferedformat": "mp4",
        }],
        "outtmpl": out_path,
        "noplaylist": True,
        "download_ranges": lambda info_dict, ydl: [
            {"start_time": start, "end_time": end}],
        "force_keyframes_at_cuts": True,
        "progress_hooks": [_hook],
        # An empty placeholder file at out_path (e.g. from mkstemp) makes
        # yt-dlp report "already downloaded" and skip the download,
        # leaving a 0-byte clip. Always replace whatever is there.
        "overwrites": True,
    }
    try:
        _extract(url, opts, download=True)
    except DownloadCancelled:
        raise
    except Exception as exc:
        raise IngestionError(
            f"Could not download {start:.0f}-{end:.0f}s of {url!r}: {exc}"
        ) from exc
    if not os.path.exists(out_path):
        raise IngestionError(f"Download finished but {out_path!r} is missing.")
    if os.path.getsize(out_path) == 0:
        os.remove(out_path)
        raise IngestionError(
            f"Download of {start:.0f}-{end:.0f}s produced an empty file.")
    got = _media_duration(out_path)
    if got is not None and got > (end - start) + MAX_OVERSHOOT_S:
        os.remove(out_path)  # never leave a full-length video on disk
        raise IngestionError(
            f"Asked for {end - start:.0f}s but got {got:.0f}s, so the whole "
            f"video was downloaded. The file was deleted.")
    return out_path
