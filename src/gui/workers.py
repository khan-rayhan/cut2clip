"""QThread workers for the GUI. Every long job runs here, never on
the GUI thread, and reports back through signals. A worker that
fails emits ``failed`` with a message; it never raises into Qt.
"""

from __future__ import annotations

import os
import shutil
import threading
import tempfile
import traceback

from PySide6.QtCore import QThread, Signal

from .. import device_info, highlights, ingestion
from ..live_monitor import LiveMonitor
from ..pipeline import process_clip


class DeviceDetectWorker(QThread):
    """Detect CPU/GPU/CUDA off the GUI thread. Detection imports
    torch and can run nvidia-smi twice (5 s timeout each), so
    doing it in the window constructor stalls first paint for
    seconds on a PC with torch installed. Emits the finished
    DeviceInfo; it never raises into Qt."""

    finished_info = Signal(object)  # DeviceInfo

    def __init__(self, force: bool = False):
        super().__init__()
        self.force = force

    def run(self) -> None:
        try:
            info = device_info.get_info(force=self.force)
        except Exception:
            info = device_info.DeviceInfo()
        self.finished_info.emit(info)


class ProbeWorker(QThread):
    finished_info = Signal(object)  # VideoInfo
    failed = Signal(str)

    def __init__(self, url: str):
        super().__init__()
        self.url = url

    def run(self) -> None:
        try:
            if ingestion.is_local_video(self.url):
                self.finished_info.emit(
                    ingestion.probe_local(self.url))
            else:
                self.finished_info.emit(ingestion.probe(self.url))
        except Exception as exc:
            self.failed.emit(str(exc))


class ClipsWorker(QThread):
    finished_windows = Signal(list)  # list[ClipWindow]
    failed = Signal(str)

    def __init__(self, url: str, top_n: int = 5,
                 clip_len: float = highlights.CLIP_LEN):
        super().__init__()
        self.url = url
        self.top_n = top_n
        self.clip_len = highlights.clamp_clip_len(clip_len)

    def run(self) -> None:
        try:
            if ingestion.is_local_video(self.url):
                # Local files have no heatmap or captions: rank the
                # windows on audio energy alone.
                info = ingestion.probe_local(self.url)
                if info.duration is None:
                    self.failed.emit("Could not read this file.")
                    return
                windows = highlights.audio_windows(
                    ingestion.local_path_from(self.url), info.duration,
                    top_n=self.top_n, clip_len=self.clip_len)
                self.finished_windows.emit(windows)
                return
            info = ingestion.probe(self.url)
            if info.duration is None:
                self.failed.emit("This URL is a live stream, not a pre-recorded video.")
                return
            comment_points, _n = ingestion.fetch_comment_points(
                self.url, info.duration)
            windows = highlights.heatmap_windows(
                info.heatmap, info.duration, top_n=self.top_n,
                clip_len=self.clip_len, comment_points=comment_points)
            if windows:
                self.finished_windows.emit(windows)
                return
            # Audio is streamed through ffmpeg and scored on the fly:
            # no part of the video or audio is saved to disk.
            audio_url, headers = ingestion.audio_stream_source(self.url)
            caption_url = info.auto_caption_urls.get("en") or next(
                iter(info.auto_caption_urls.values()), None)
            windows = highlights.combined_windows(
                audio_url, caption_url, info.duration, top_n=self.top_n,
                clip_len=self.clip_len, audio_headers=headers)
            self.finished_windows.emit(windows)
        except Exception as exc:
            self.failed.emit(str(exc))


# Cooperative cancel: raised from progress callbacks, surfaces at
# the next progress report (download hook, model download, encode
# frames), never by killing a thread mid-write. Defined in
# ingestion so download_section can re-raise it unwrapped.
ClipCancelled = ingestion.DownloadCancelled


class VodClipWorker(QThread):
    """Download one highlight window, then run the Phase 3 pipeline
    on it. Emits progress lines for the log pane and ``progress_pct``
    (percent 0-100 plus a stage label) for the progress bar."""
    progress = Signal(str)
    progress_pct = Signal(int, str)
    finished_file = Signal(str)  # output path
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, url: str, start: float, end: float,
                 out_path: str, model: str = "tiny",
                 caption_style: str = "hormozi", device: str = "auto",
                 performance_mode: str = "auto",
                 aspect: str = "vertical",
                 caption_language: str | None = None,
                 effects: list | None = None,
                 music_path: str | None = None,
                 music_volume: float = 0.25,
                 framing_offset: float = 0.0,
                 framing_zoom: float = 1.0,
                 framing_keyframes=None,
                 caption_custom: dict | None = None,
                 manual_layout: dict | None = None):
        super().__init__()
        self.url = url
        # Named window_start/window_end on purpose: ``start`` would
        # shadow QThread.start() and break the worker.
        self.window_start = start
        self.window_end = end
        self.out_path = out_path
        self.model = model
        self.caption_style = caption_style
        self.device = device
        self.performance_mode = performance_mode
        self.aspect = aspect
        self.caption_language = caption_language
        self.effects = list(effects or [])
        self.music_path = music_path
        self.music_volume = music_volume
        self.framing_offset = framing_offset
        self.framing_zoom = framing_zoom
        self.framing_keyframes = framing_keyframes
        self.caption_custom = caption_custom
        self.manual_layout = manual_layout
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        """Ask this clip to stop at its next progress report."""
        self._cancel_event.set()

    @property
    def cancel_requested(self) -> bool:
        return self._cancel_event.is_set()

    def _check_cancelled(self) -> None:
        if self._cancel_event.is_set():
            raise ClipCancelled()

    def _pipeline_progress(self, frac, label) -> None:
        self._check_cancelled()
        self.progress_pct.emit(int(round(8 + 92 * frac)), label)

    def run(self) -> None:
        try:
            self._check_cancelled()
            self.progress.emit(
                f"Downloading {self.window_start:.0f}-{self.window_end:.0f}s ...")
            # The download is the first 8% of the bar; yt-dlp's
            # progress hook drives it, so a slow download visibly
            # moves instead of looking frozen at 3%.
            self.progress_pct.emit(0, "Downloading…")

            def _download_progress(frac, label):
                self._check_cancelled()
                if frac is None:
                    self.progress.emit(label)
                else:
                    self.progress_pct.emit(int(round(8 * frac)), label)

            # A fresh folder, not mkstemp: a pre-created empty file makes
            # yt-dlp skip the download as "already downloaded".
            tmp_dir = tempfile.mkdtemp(prefix="cut2clip-dl-")
            tmp = os.path.join(tmp_dir, "section.mp4")
            try:
                if ingestion.is_local_video(self.url):
                    self.progress.emit("Cutting section from file ...")
                    ingestion.extract_section_local(
                        self.url, self.window_start, self.window_end, tmp,
                        cancel_cb=self._check_cancelled)
                    self.progress_pct.emit(8, "Section cut")
                else:
                    ingestion.download_section(self.url, self.window_start,
                                               self.window_end, tmp,
                                               progress_cb=_download_progress)
                self.progress.emit("Downloaded. Reframing and captioning ...")
                self.progress_pct.emit(8, "Downloaded")
                # Download takes the first 8% of the bar; the pipeline
                # (transcribe + reframe/encode) spans the remaining 92%.
                process_clip(tmp, self.out_path, model=self.model,
                             caption_style=self.caption_style,
                             device=self.device, performance_mode=self.performance_mode,
                             aspect=self.aspect,
                             caption_language=self.caption_language,
                             effects=self.effects,
                             music_path=self.music_path,
                             music_volume=self.music_volume,
                             framing_offset=self.framing_offset,
                             framing_zoom=self.framing_zoom,
                             framing_keyframes=self.framing_keyframes,
                             caption_custom=self.caption_custom,
                             manual_layout=self.manual_layout,
                             log=self.progress.emit,
                             progress_cb=self._pipeline_progress,
                             cancel_cb=self._check_cancelled)
            finally:
                shutil.rmtree(tmp_dir, ignore_errors=True)
            self._check_cancelled()
            self.finished_file.emit(self.out_path)
        except ClipCancelled:
            # No partial output is promoted by the pipeline, and a
            # cancelled download leaves only the temp folder, which
            # the finally above removed.
            self.cancelled.emit()
        except Exception as exc:
            self.failed.emit(str(exc))


class LiveWorker(QThread):
    """Run the Phase 2 live monitor until stopped. Forwards spike
    and clip events to the GUI."""
    event = Signal(dict)
    failed = Signal(str)
    stopped = Signal()

    def __init__(self, url: str, out_dir: str, z_threshold: float = 2.5,
                 model: str = "tiny", caption_style: str = "hormozi",
                 performance_mode: str = "auto", device: str = "auto",
                 aspect: str = "vertical",
                 caption_language: str | None = None,
                 effects: list | None = None,
                 music_path: str | None = None,
                 music_volume: float = 0.25,
                 caption_custom: dict | None = None,
                 clip_len: float = highlights.CLIP_LEN):
        super().__init__()
        self.url = url
        self.out_dir = out_dir
        self.clip_len = highlights.clamp_clip_len(clip_len)
        self.z_threshold = z_threshold
        self.model = model
        self.caption_style = caption_style
        self.performance_mode = performance_mode
        self.device = device
        self.aspect = aspect
        self.caption_language = caption_language
        self.effects = list(effects or [])
        self.music_path = music_path
        self.music_volume = music_volume
        self.caption_custom = caption_custom
        self._monitor: LiveMonitor | None = None

    def _on_event(self, event: dict) -> None:
        self.event.emit(event)

    def run(self) -> None:
        try:
            self._monitor = LiveMonitor(
                self.url, self.out_dir, z_threshold=self.z_threshold,
                on_event=self._on_event, model=self.model,
                caption_style=self.caption_style,
                performance_mode=self.performance_mode, device=self.device,
                aspect=self.aspect, caption_language=self.caption_language,
                effects=self.effects, music_path=self.music_path,
                music_volume=self.music_volume,
                caption_custom=self.caption_custom,
                clip_len=self.clip_len)
            self._monitor.run()
        except Exception:
            # The full traceback, not just str(exc): streamlink's
            # NoPluginError has an EMPTY message, so the GUI used to
            # show "Monitor failed: " with no cause at all. The live
            # log pane scrolls, so the whole traceback is shown and
            # a future failure is diagnosable from the log alone.
            self.failed.emit(traceback.format_exc())
        finally:
            self.stopped.emit()

    def stop(self, abort_processing: bool = False) -> None:
        """Stop monitoring. Clips already cut keep processing unless
        ``abort_processing`` is set (used when the window closes)."""
        if self._monitor is not None:
            self._monitor.stop(abort_processing=abort_processing)


class YtDlpCheckWorker(QThread):
    """Ask PyPI for the newest yt-dlp. Emits one dict:
    {"installed": str|None, "latest": str|None} — latest is None
    when PyPI could not be reached."""

    result = Signal(dict)

    def run(self) -> None:
        from .. import updates

        self.result.emit({
            "installed": updates.installed_ytdlp_version(),
            "latest": updates.latest_ytdlp_version(),
        })


class YtDlpUpdateWorker(QThread):
    """Upgrade yt-dlp by downloading the latest wheel from PyPI
    and installing it — pip from source, verified direct wheel
    into the user data dir when frozen. Emits MB progress while
    the wheel downloads, an "Installing…" state while it
    installs, then (ok, message)."""

    progress = Signal(int, str)  # percent, label
    finished_update = Signal(bool, str)

    def run(self) -> None:
        from .. import updates

        def _progress(downloaded, total, phase):
            if phase == "installing":
                self.progress.emit(0, "Installing…")
                return
            if total:
                pct = int(round(100 * downloaded / total))
                self.progress.emit(
                    max(0, min(100, pct)),
                    f"{downloaded / (1024 * 1024):.1f} / "
                    f"{total / (1024 * 1024):.1f} MB")
            else:
                self.progress.emit(
                    0, f"{downloaded / (1024 * 1024):.1f} MB")

        ok, message = updates.update_ytdlp(progress_cb=_progress)
        self.finished_update.emit(ok, message)


class AppUpdateCheckWorker(QThread):
    """Ask GitHub for the latest Cut2Clip release. Emits the
    check dict, or {"error": message} when the check failed."""

    result = Signal(dict)

    def __init__(self, current_version: str):
        super().__init__()
        self.current_version = current_version

    def run(self) -> None:
        from .. import updates

        try:
            result = updates.check_cut2clip_update(self.current_version)
        except Exception as exc:
            result = None
            error = str(exc)
        else:
            error = None
        if result is None:
            self.result.emit({"error": error or "could not reach GitHub"})
        else:
            self.result.emit(result)


class AppDownloadWorker(QThread):
    """Download a release installer with progress. Emits the
    finished path, or a failure message."""

    progress = Signal(int, str)  # percent, label
    finished_file = Signal(str)
    failed = Signal(str)

    def __init__(self, url: str, dest_path: str,
                 expected_sha256: str | None = None,
                 expected_size: int | None = None):
        super().__init__()
        self.url = url
        self.dest_path = dest_path
        self.expected_sha256 = expected_sha256
        self.expected_size = expected_size

    def run(self) -> None:
        from .. import updates

        try:
            def _progress(downloaded, total):
                if total:
                    pct = int(round(100 * downloaded / total))
                    self.progress.emit(max(0, min(100, pct)),
                                       f"{downloaded // 1024} KB")
                else:
                    self.progress.emit(0, f"{downloaded // 1024} KB")

            # Installer integrity: GitHub hosts only, size cap,
            # and SHA-256/size verification when the release API
            # reported them. A failed check deletes the download
            # inside download_file, so it can never be launched.
            updates.download_file(
                self.url, self.dest_path, progress_cb=_progress,
                allowed_hosts=updates.INSTALLER_ALLOWED_HOSTS,
                max_bytes=updates.MAX_INSTALLER_BYTES,
                expected_sha256=self.expected_sha256,
                expected_size=self.expected_size)
            if os.path.getsize(self.dest_path) <= 0:
                raise OSError("Downloaded installer is empty.")
            self.finished_file.emit(self.dest_path)
        except Exception as exc:
            # Never leave a partial (or empty) installer in
            # Downloads: download_file() already renames into
            # place only on success, but the empty-file check
            # above can still fail after a complete write.
            try:
                os.unlink(self.dest_path)
            except OSError:
                pass
            self.failed.emit(str(exc))


class TaskWorker(QThread):
    """Run one callable off the GUI thread (thumbnail extraction,
    audio extraction). Emits its return value, or a failure."""

    finished_result = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, *args, **kwargs):
        super().__init__()
        self._fn = fn
        self._args = args
        self._kwargs = kwargs

    def run(self) -> None:
        try:
            self.finished_result.emit(self._fn(*self._args, **self._kwargs))
        except Exception as exc:
            self.failed.emit(str(exc))
