"""Thumbnail generation for Cut2Clip.

Extracts a representative frame from a finished clip as a JPEG
(midpoint by default, or a chosen time), centre-cropped to the
requested size. Wired into the Review panel's "Save thumbnail"
button.

Fixed from the 100-file zip version (2026-12-16): it imported
performance helpers that do not exist, called two helper functions
that were never defined, read the ffprobe duration from the wrong
JSON path, clamped the seek to the exact end of the video (no
frame there), ignored ffmpeg failures and returned a path to a
file that was never written, and passed a wrong keyword to its
own generator.
"""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from typing import Any, Callable, Optional

from .performance import ffmpeg_timeout


@dataclass
class ThumbnailSpec:
    name: str
    width: int
    height: int
    keep_aspect: bool = True


THUMBNAIL_SPECS: tuple[ThumbnailSpec, ...] = (
    ThumbnailSpec("vertical-405x720", 405, 720, True),    # 9:16
    ThumbnailSpec("vertical-720x1280", 720, 1280, True),  # 9:16 HD
    ThumbnailSpec("square-720x720", 720, 720, True),      # 1:1
    ThumbnailSpec("landscape-1280x720", 1280, 720, True),  # 16:9
)

DEFAULT_SPEC = THUMBNAIL_SPECS[1]


class FrameExtractor:
    """Extracts one frame from a video at a given time with FFmpeg."""

    _thumb_dir_name = "_thumbnails"

    @staticmethod
    def _thumb_dir(output_dir: str) -> str:
        folder = os.path.join(output_dir, FrameExtractor._thumb_dir_name)
        os.makedirs(folder, exist_ok=True)
        return folder

    @staticmethod
    def video_duration(video_path: str) -> float | None:
        try:
            result = subprocess.run(
                ["ffprobe", "-v", "error",
                 "-show_entries", "format=duration",
                 "-of", "json", video_path],
                capture_output=True, text=True, timeout=15)
            if result.returncode != 0:
                return None
            duration = json.loads(result.stdout)["format"]["duration"]
            return float(duration)
        except Exception:
            return None

    # Names from the zip version, kept working.
    _ffprobe_duration = staticmethod(
        lambda p: ({"duration": d} if (d := FrameExtractor.video_duration(p))
                   else None))
    _get_video_duration = staticmethod(video_duration)

    @staticmethod
    def extract_frame(video_path: str, time_sec: float,
                      thumb_dir: str | None = None,
                      spec: ThumbnailSpec | None = None) -> str:
        """Extract a frame at *time_sec*; returns the JPEG path.
        Raises RuntimeError when FFmpeg cannot produce it."""
        if not os.path.isfile(video_path):
            raise RuntimeError(f"Video not found: {video_path!r}")
        spec = spec or DEFAULT_SPEC
        duration = FrameExtractor.video_duration(video_path)
        # Seek inside the video: at exactly `duration` there is no
        # frame, so clamp to just before the end.
        latest = max(0.0, duration - 0.1) if duration else max(0.0, time_sec)
        t = max(0.0, min(latest, float(time_sec)))
        folder = FrameExtractor._thumb_dir(
            thumb_dir or os.path.dirname(os.path.abspath(video_path)))
        base = os.path.splitext(os.path.basename(video_path))[0]
        out_path = os.path.join(folder, f"{base}_t{t:.1f}s.jpg")
        cmd = [
            "ffmpeg", "-y", "-v", "error",
            "-ss", f"{t:.3f}", "-i", video_path,
            "-vf", (f"scale={spec.width}:{spec.height}:"
                    f"force_original_aspect_ratio=increase,"
                    f"crop={spec.width}:{spec.height}"),
            "-frames:v", "1", "-q:v", "2", out_path,
        ]
        result = subprocess.run(cmd, capture_output=True, text=True,
                                timeout=ffmpeg_timeout(60))
        if result.returncode != 0 or not os.path.isfile(out_path) \
                or os.path.getsize(out_path) == 0:
            raise RuntimeError(
                f"ffmpeg thumbnail failed: {result.stderr[-300:]}")
        return out_path


class ThumbnailGenerator:
    """Midpoint thumbnail for a clip, with optional progress."""

    def __init__(self, thumb_dir: str | None = None,
                 spec: ThumbnailSpec | None = None,
                 progress_callback: Optional[Callable[[dict], Any]] = None):
        self.thumb_dir = thumb_dir
        self.spec = spec or DEFAULT_SPEC
        self.progress_callback = progress_callback

    def generate_for_clip(self, input_path: str, output_path: str) -> str:
        """Thumbnail for the finished clip at *output_path*, stored
        in ``_thumbnails`` beside it."""
        return self.generate(
            output_path,
            self.thumb_dir or os.path.dirname(os.path.abspath(output_path)))

    def generate(self, input_path: str, thumb_dir: str) -> str:
        duration = FrameExtractor.video_duration(input_path)
        mid = duration / 2.0 if duration else 0.0
        self._emit(0.0, "Extracting thumbnail…")
        path = FrameExtractor.extract_frame(
            input_path, time_sec=mid, thumb_dir=thumb_dir, spec=self.spec)
        self._emit(1.0, "Thumbnail saved")
        return path

    def _emit(self, frac: float, label: str) -> None:
        if self.progress_callback:
            self.progress_callback({
                "type": "thumbnail",
                "pct": int(round(frac * 100)),
                "label": label,
            })


def generate_thumbnail(video_path: str, output_dir: str | None = None,
                       spec: ThumbnailSpec | None = None,
                       progress_callback: Optional[Callable[[dict], Any]] = None,
                       time_sec: float | None = None) -> str:
    """One-shot thumbnail; midpoint unless *time_sec* is given."""
    folder = output_dir or os.path.dirname(os.path.abspath(video_path))
    if time_sec is not None:
        return FrameExtractor.extract_frame(
            video_path, time_sec, thumb_dir=folder, spec=spec)
    generator = ThumbnailGenerator(
        thumb_dir=folder, spec=spec, progress_callback=progress_callback)
    return generator.generate(video_path, folder)
