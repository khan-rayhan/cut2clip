"""Auto-framing for Phase 3: turn a landscape clip into 1080x1920.

The subject (largest face, else largest detected person, else the
centre of the frame) is tracked with an exponential moving average
so the crop never jumps. One subject means a full 9:16 crop. Two or
more subjects held for at least 3 seconds means split-screen:
content on top, speaker on the bottom.

Detection is detector-agnostic: MediaPipe Face Detection is the
primary detector (CPU-friendly), YOLOv8 person detection is the
fallback and the GPU path. Both are imported lazily so a machine
without one of them still runs.
"""

from __future__ import annotations

import atexit
import os
import subprocess
import tempfile

import cv2
import numpy as np

from .keyframes import interpolate_framing, interpolate_keyframes

OUT_W, OUT_H = 1080, 1920
SPLIT_TOP_FRAC = 0.55  # top part of a split-screen frame

# v2 output aspects: name -> (width, height). "vertical" is the
# original 9:16 behaviour and the default everywhere.
ASPECTS: dict[str, tuple[int, int]] = {
    "vertical": (1080, 1920),
    "square": (1080, 1080),
    "landscape": (1920, 1080),
}


def aspect_size(name: str) -> tuple[int, int]:
    """Output (width, height) for an aspect name. Raises ValueError
    on an unknown name."""
    try:
        return ASPECTS[name]
    except KeyError as exc:
        raise ValueError(
            f"Unknown aspect {name!r}; choose one of "
            f"{', '.join(ASPECTS)}") from exc

# ---------------------------------------------------------------- pure helpers

def ema_smooth(values: list[float], alpha: float = 0.3) -> list[float]:
    """Exponential moving average. The first value passes through."""
    out: list[float] = []
    current: float | None = None
    for value in values:
        current = value if current is None else alpha * value + (1 - alpha) * current
        out.append(current)
    return out


def crop_x_for_center(frame_w: int, crop_w: int, cx: float) -> int:
    """Left edge of a crop of width ``crop_w`` centred on ``cx``,
    clamped so the crop stays inside the frame."""
    x = int(round(cx - crop_w / 2))
    return max(0, min(frame_w - crop_w, x))


def decide_layout(n_faces_per_sample: list[int],
                  min_seconds: float = 3.0,
                  sample_fps: float = 2.0) -> str:
    """'split' when two or more faces are visible for at least
    ``min_seconds`` of sampled time, else 'single'."""
    need = int(min_seconds * sample_fps)
    return "split" if sum(1 for n in n_faces_per_sample if n >= 2) >= need else "single"


def fit_size(src_w: int, src_h: int, box_w: int, box_h: int) -> tuple[int, int]:
    """Largest size with the source's aspect ratio that fits in the box."""
    s = min(box_w / src_w, box_h / src_h)
    return max(1, int(round(src_w * s))), max(1, int(round(src_h * s)))


def panel_crop_size(frame_w: int, frame_h: int,
                    panel_w: int, panel_h: int) -> tuple[int, int]:
    """Largest crop of the frame that has the panel's aspect ratio, so
    resizing it to the panel never stretches or squashes the picture."""
    aspect = panel_w / panel_h
    crop_h = frame_h
    crop_w = int(round(crop_h * aspect))
    if crop_w > frame_w:
        crop_w = frame_w
        crop_h = int(round(crop_w / aspect))
    return crop_w, crop_h


def content_panel(frame: np.ndarray, panel_w: int, panel_h: int) -> np.ndarray:
    """The whole frame, fitted without distortion, over a blurred and
    darkened copy of itself so the leftover space is not black."""
    h, w = frame.shape[:2]
    fw, fh = fit_size(w, h, panel_w, panel_h)
    fg = cv2.resize(frame, (fw, fh), interpolation=cv2.INTER_AREA)
    if (fw, fh) == (panel_w, panel_h):
        return fg
    cw, ch = panel_crop_size(w, h, panel_w, panel_h)
    y, x = (h - ch) // 2, (w - cw) // 2
    bg = cv2.resize(frame[y:y + ch, x:x + cw],
                    (max(1, panel_w // 8), max(1, panel_h // 8)),
                    interpolation=cv2.INTER_AREA)
    bg = cv2.GaussianBlur(bg, (0, 0), 3)
    bg = cv2.resize(bg, (panel_w, panel_h), interpolation=cv2.INTER_LINEAR)
    bg = cv2.convertScaleAbs(bg, alpha=0.45)
    oy, ox = (panel_h - fh) // 2, (panel_w - fw) // 2
    bg[oy:oy + fh, ox:ox + fw] = fg
    return bg


# ---------------------------------------------------------------- detectors

_mediapipe_detector = None
_MEDIAPIPE_MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/face_detector/"
    "blaze_face_short_range/float16/1/blaze_face_short_range.tflite")


# The real BlazeFace short-range model is ~230 KB; anything far
# smaller is a truncated download or an error page, not a model.
_MEDIAPIPE_MODEL_MIN_BYTES = 50_000


def _is_valid_mediapipe_model(path: str) -> bool:
    """True when *path* looks like a complete TFLite model:
    plausible size and the TFL3 flatbuffer identifier at
    bytes 4..8."""
    try:
        if os.path.getsize(path) < _MEDIAPIPE_MODEL_MIN_BYTES:
            return False
        with open(path, "rb") as f:
            header = f.read(8)
    except OSError:
        return False
    return len(header) == 8 and header[4:8] == b"TFL3"


def _mediapipe_model_path(path: str | None = None) -> str:
    """Local copy of the BlazeFace model, downloaded once on demand.

    Corrupt guard (ECC audit, 2026-12-13), following the Whisper
    download pattern: bytes land in a temp file with a timeout,
    are validated (size + TFLite magic), and are atomically
    renamed into place. A partial/corrupt file is therefore
    never left at the final path — and if one is already there
    from an older interrupted download, it is re-downloaded
    instead of breaking face detection forever."""
    if path is None:
        here = os.path.dirname(os.path.abspath(__file__))
        path = os.path.normpath(os.path.join(
            here, "..", "models", "blaze_face_short_range.tflite"))
    if _is_valid_mediapipe_model(path):
        return path
    import urllib.request
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(
        prefix=".blaze-face-", dir=os.path.dirname(os.path.abspath(path)))
    try:
        request = urllib.request.Request(
            _MEDIAPIPE_MODEL_URL, headers={"User-Agent": "Cut2Clip"})
        with urllib.request.urlopen(request, timeout=60) as resp:
            with os.fdopen(fd, "wb") as out:
                fd = None  # owned by the file object now
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
        if not _is_valid_mediapipe_model(tmp_path):
            raise RuntimeError(
                "Downloaded MediaPipe model failed validation "
                "(truncated or not a TFLite model).")
        os.replace(tmp_path, path)
    except BaseException:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise
    return path


def close_detectors() -> None:
    """Release the MediaPipe detector. Registered with atexit: left to
    ``__del__`` at interpreter shutdown it raises a noisy TypeError."""
    global _mediapipe_detector
    detector, _mediapipe_detector = _mediapipe_detector, None
    if detector is not None:
        try:
            detector.close()
        except Exception:
            pass


atexit.register(close_detectors)


def detect_faces_mediapipe(frame: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Face boxes (x, y, w, h) in pixels, or [] when MediaPipe is
    missing or finds nothing. Uses the Tasks API (the legacy
    Solutions API was removed in mediapipe 1.x)."""
    global _mediapipe_detector
    try:
        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions
        from mediapipe.tasks.python.vision import (
            FaceDetector, FaceDetectorOptions)
    except ImportError:
        return []
    if _mediapipe_detector is None:
        try:
            options = FaceDetectorOptions(
                base_options=BaseOptions(
                    model_asset_path=_mediapipe_model_path()),
                min_detection_confidence=0.5)
            _mediapipe_detector = FaceDetector.create_from_options(options)
        except Exception:
            return []
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
    result = _mediapipe_detector.detect(image)
    boxes = []
    for det in result.detections:
        bb = det.bounding_box
        boxes.append((bb.origin_x, bb.origin_y, bb.width, bb.height))
    return boxes


_yolo_session = None
_yolo_failed = False


def _yolo_model_path() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.normpath(os.path.join(here, "..", "models", "yolov8n.onnx"))


def detect_persons_yolo(frame: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Person boxes (x, y, w, h) via YOLOv8n on ONNX Runtime, or []
    when onnxruntime is missing or finds nobody. The model loads
    once and is reused. ONNX Runtime is used instead of ultralytics
    plus torch: it is a 12 MB model and a small runtime instead of a
    2 GB dependency, which matters for a desktop app download.
    YOLOv8 output is [1, 84, 8400]: 4 box values plus 80 class
    scores per anchor; class 0 is "person"."""
    global _yolo_session, _yolo_failed
    if _yolo_failed:
        return []
    try:
        import onnxruntime as ort
    except ImportError:
        _yolo_failed = True
        return []
    if _yolo_session is None:
        try:
            available = ort.get_available_providers()
            providers = (["CUDAExecutionProvider", "CPUExecutionProvider"]
                         if "CUDAExecutionProvider" in available
                         else ["CPUExecutionProvider"])
            session_options = ort.SessionOptions()
            session_options.intra_op_num_threads = max(1, min(4, os.cpu_count() or 2))
            session_options.inter_op_num_threads = 1
            session_options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
            session_options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            _yolo_session = ort.InferenceSession(
                _yolo_model_path(), sess_options=session_options,
                providers=providers)
        except Exception:
            _yolo_failed = True
            return []
    h, w = frame.shape[:2]
    size = 640
    scale = min(size / w, size / h)
    new_w, new_h = int(w * scale), int(h * scale)
    resized = cv2.resize(frame, (new_w, new_h))
    padded = np.full((size, size, 3), 114, dtype=np.uint8)
    padded[:new_h, :new_w] = resized
    rgb = cv2.cvtColor(padded, cv2.COLOR_BGR2RGB)
    tensor = (rgb.astype(np.float32) / 255.0).transpose(2, 0, 1)[None, ...]
    output = _yolo_session.run(None, {"images": tensor})[0][0]  # [84, 8400]
    output = output.T  # [8400, 84]
    scores = output[:, 4:]
    best_class = scores.argmax(axis=1)
    best_score = scores.max(axis=1)
    keep = (best_class == 0) & (best_score > 0.5)
    if not keep.any():
        return []
    boxes_xywh = output[keep, :4]
    boxes_xywh[:, 0] -= boxes_xywh[:, 2] / 2  # cx -> x1
    boxes_xywh[:, 1] -= boxes_xywh[:, 3] / 2  # cy -> y1
    # Undo the letterbox: back to original frame pixels.
    boxes_xywh /= scale
    boxes = boxes_xywh.tolist()
    confidences = best_score[keep].tolist()
    indices = cv2.dnn.NMSBoxes(boxes, confidences, 0.5, 0.45)
    result = []
    for i in indices:
        x, y, bw, bh = (int(v) for v in boxes[i])
        result.append((max(0, x), max(0, y),
                       min(bw, w - max(0, x)), min(bh, h - max(0, y))))
    return result


def pick_subject(frame: np.ndarray) -> tuple[int, int, int, int] | None:
    """The subject box to track: largest face, else largest person."""
    faces = detect_faces_mediapipe(frame)
    if faces:
        return max(faces, key=lambda b: b[2] * b[3])
    persons = detect_persons_yolo(frame)
    if persons:
        return max(persons, key=lambda b: b[2] * b[3])
    return None


# ---------------------------------------------------------------- framer

class Framer:
    """Computes a crop trajectory for one video, then reframes it."""

    def __init__(self, video_path: str, sample_fps: float | None = None,
                 alpha: float = 0.3, detection_width: int | None = None,
                 performance_mode: str = "balanced",
                 aspect: str = "vertical",
                 offset_frac: float = 0.0,
                 zoom: float = 1.0,
                 keyframes=None):
        from .performance import get_profile
        profile = get_profile(performance_mode)
        self.sample_fps = max(0.25, float(sample_fps if sample_fps is not None else profile.sample_fps))
        self.detection_width = max(320, int(detection_width or profile.detection_width))
        self.performance_mode = performance_mode
        self.video_path = video_path
        self.alpha = alpha
        self.aspect = aspect
        self.out_w, self.out_h = aspect_size(aspect)
        # Review reframe: shift the tracked centre by this fraction
        # of the crop width (-1..1) and zoom in by this factor (>=1).
        self.offset_frac = max(-1.0, min(1.0, float(offset_frac)))
        self.zoom = max(1.0, float(zoom))
        # Manual keyframes: [(time_s, offset_frac, zoom, ...)] in
        # clip-relative seconds — time-varying framing interpolated
        # between the points, anchored at the slider values at t=0.
        self.keyframes = sorted(keyframes or [])
        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            raise ValueError(f"Could not open video {video_path!r}")
        self.fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        self.frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        self.w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        self.h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        cap.release()
        self.duration = self.frame_count / self.fps if self.fps else 0.0
        # Frames between detector samples. Trajectory timing must use the
        # real rate (fps / step): rounding the step makes it differ from
        # sample_fps (25 fps at 2 Hz gives 2.08 Hz), so a 40 s clip's
        # camera path drifted about a second ahead of the subject.
        self.step = max(1, int(round(self.fps / self.sample_fps)))
        ratio = self.out_w / self.out_h
        self.crop_w = int(round(self.h * ratio))
        self.crop_h = self.h
        if self.crop_w > self.w:
            # Source is narrower than the target aspect (tall phone
            # footage): keep the full width and crop the height
            # instead of stretching.
            self.crop_w = self.w
            self.crop_h = min(self.h, int(round(self.w / ratio)))
        self.layout = "single"
        self.centers: list[float] = []  # smoothed subject centre-x per sample

    def compute_trajectory(self) -> str:
        """Sample only required timestamps and run detectors on scaled frames.

        Seeking to the next sample avoids decoding every intervening frame on
        long-GOP footage. Detection is performed on a bounded-width copy, while
        crop coordinates are mapped back to the original frame.
        """
        cap = cv2.VideoCapture(self.video_path)
        if not cap.isOpened():
            raise ValueError(f"Could not open video {self.video_path!r}")
        raw_centers: list[float] = []
        face_counts: list[int] = []
        frame_index = 0
        step = self.step
        try:
            while frame_index < self.frame_count:
                cap.set(cv2.CAP_PROP_POS_FRAMES, frame_index)
                ok, frame = cap.read()
                if not ok:
                    break
                h, w = frame.shape[:2]
                scale = min(1.0, self.detection_width / max(1, w))
                if scale < 1.0:
                    small = cv2.resize(frame, (max(1, int(w * scale)),
                                               max(1, int(h * scale))),
                                       interpolation=cv2.INTER_AREA)
                else:
                    small = frame
                faces = detect_faces_mediapipe(small)
                box = max(faces, key=lambda b: b[2] * b[3]) if faces else None
                if box is None:
                    persons = detect_persons_yolo(small)
                    if persons:
                        box = max(persons, key=lambda b: b[2] * b[3])
                face_counts.append(len(faces))
                if box is not None:
                    raw_centers.append((box[0] + box[2] / 2) / scale)
                else:
                    raw_centers.append(self.w / 2)
                frame_index += step
        finally:
            cap.release()
        self.centers = ema_smooth(raw_centers, self.alpha)
        self.layout = decide_layout(face_counts,
                                    sample_fps=self.fps / self.step)
        return self.layout

    def _center_at(self, t: float) -> float:
        """Smoothed subject centre-x at time ``t`` (linear interp)."""
        if not self.centers:
            return self.w / 2
        pos = t * self.fps / self.step
        i = int(pos)
        if i >= len(self.centers) - 1:
            return self.centers[-1]
        frac = pos - i
        return self.centers[i] * (1 - frac) + self.centers[i + 1] * frac

    def _framing_at(self, t: float):
        """(offset, zoom) at clip time ``t``: the keyframes
        interpolated, or the whole-clip slider values when there
        are none."""
        return interpolate_keyframes(self.keyframes, t,
                                     self.offset_frac, self.zoom)

    def _framing_xyz_at(self, t: float):
        """(x offset, y offset, zoom) at clip time ``t``."""
        return interpolate_framing(self.keyframes, t,
                                   self.offset_frac, self.zoom)

    def _reframe_frame(self, frame: np.ndarray, t: float) -> np.ndarray:
        offset, y_offset, zoom = self._framing_xyz_at(t)
        cx = self._center_at(t) + offset * self.crop_w
        if self.layout == "single":
            cw = max(2, int(round(self.crop_w / zoom)))
            ch = max(2, int(round(self.crop_h / zoom)))
            x = crop_x_for_center(self.w, cw, cx)
            y = max(0, min(self.h - ch,
                           int(round((self.h - ch) / 2
                                     + y_offset * ch))))
            crop = frame[y:y + ch, x:x + cw]
            return cv2.resize(crop, (self.out_w, self.out_h))
        # Split-screen: content on top, speaker on the bottom.
        top_h = int(self.out_h * SPLIT_TOP_FRAC)
        bottom_h = self.out_h - top_h
        content = content_panel(frame, self.out_w, top_h)
        crop_w, crop_h = panel_crop_size(self.w, self.h, self.out_w, bottom_h)
        cw = max(2, int(round(crop_w / zoom)))
        ch = max(2, int(round(crop_h / zoom)))
        x = crop_x_for_center(self.w, cw, cx)
        y = max(0, min(self.h - ch,
                       int(round((self.h - ch) / 2 + y_offset * ch))))
        speaker = cv2.resize(frame[y:y + ch, x:x + cw],
                             (self.out_w, bottom_h))
        return np.vstack([content, speaker])

    def reframe_video(self, output_path: str, ass_path: str | None = None,
                      progress_cb=None, video_filters: str | None = None,
                      music_path: str | None = None,
                      music_volume: float = 0.25,
                      music_has_voice: bool = True) -> str:
        """Stream reframed frames directly to FFmpeg for a single encode.

        This removes the previous intermediate MPEG-4 file and its extra
        H.264 re-encode. Original audio is muxed in the same FFmpeg pass.
        ``progress_cb`` (optional) is called with the fraction of frames
        fed to FFmpeg so far (0..1), throttled to whole-percent changes.

        ``video_filters`` (optional) is an ffmpeg ``-vf`` fragment
        (cinematic effects); it runs before the caption burn-in, in
        the same encode. ``music_path`` (optional) mixes a music track
        under the clip's voice in the same pass, ducked by a
        sidechain compressor when the clip has a voice track.
        """
        from .performance import (ffmpeg_timeout, ffmpeg_video_args,
                                  get_profile)
        if not self.centers:
            self.compute_trajectory()
        get_profile(self.performance_mode)  # validate the selected profile
        # Video filter chain: effects first, then the caption burn-in,
        # all in the one encode that writes the output.
        vf_parts: list[str] = []
        if video_filters:
            vf_parts.append(video_filters)
        if ass_path:
            vf_parts.append(f"ass={_escape_filter_path(ass_path)}")
        vf = ",".join(vf_parts) if vf_parts else None
        cmd = ["ffmpeg", "-y", "-v", "error",
               "-f", "rawvideo", "-pix_fmt", "bgr24",
               "-s", f"{self.out_w}x{self.out_h}", "-r", str(self.fps),
               "-i", "-",
               "-i", self.video_path]
        if music_path:
            from .effects import music_audio_chain
            cmd += ["-stream_loop", "-1", "-i", music_path]
            graph = (f"[0:v]{vf or 'null'}[vout];"
                     + music_audio_chain(music_volume, music_has_voice))
            cmd += ["-filter_complex", graph,
                    "-map", "[vout]", "-map", "[aout]",
                    *ffmpeg_video_args(self.performance_mode),
                    "-c:a", "aac", "-shortest", "-movflags", "+faststart"]
        else:
            cmd += ["-map", "0:v:0", "-map", "1:a:0?"]
            if vf:
                cmd += ["-vf", vf]
            cmd += [*ffmpeg_video_args(self.performance_mode), "-c:a", "aac",
                    "-shortest", "-movflags", "+faststart"]
        cmd.append(output_path)
        cap = cv2.VideoCapture(self.video_path)
        if not cap.isOpened():
            raise ValueError(f"Could not open video {self.video_path!r}")
        import tempfile as _tempfile
        with _tempfile.TemporaryFile() as err_file:
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                    stderr=err_file)
            # Watchdog: a hung encode must not hang the clip job
            # forever; the ceiling scales with clip length and is
            # generous for slow PCs. (ECC audit, 2026-12-13.)
            import threading as _threading
            encode_timeout = ffmpeg_timeout(self.duration)
            timed_out = _threading.Event()

            def _kill_on_timeout():
                timed_out.set()
                try:
                    proc.kill()
                except OSError:
                    pass

            watchdog = _threading.Timer(encode_timeout,
                                        _kill_on_timeout)
            watchdog.daemon = True
            watchdog.start()
            frames_written = 0
            last_pct = -1
            try:
                while True:
                    ok, frame = cap.read()
                    if not ok:
                        break
                    out = self._reframe_frame(frame, frames_written / self.fps)
                    proc.stdin.write(memoryview(out))
                    frames_written += 1
                    if progress_cb is not None and self.frame_count:
                        pct = int(100 * frames_written / self.frame_count)
                        if pct != last_pct:
                            last_pct = pct
                            progress_cb(frames_written / self.frame_count)
                proc.stdin.close()
                return_code = proc.wait(timeout=encode_timeout)
            except Exception:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                if timed_out.is_set():
                    raise RuntimeError(
                        f"ffmpeg encode timed out after "
                        f"{encode_timeout:.0f}s")
                raise
            finally:
                watchdog.cancel()
                cap.release()
            if timed_out.is_set():
                err_file.seek(0)
                error = err_file.read().decode(
                    "utf-8", errors="replace")[-1200:]
                raise RuntimeError(
                    f"ffmpeg encode timed out after "
                    f"{encode_timeout:.0f}s: {error}")
            if return_code != 0:
                err_file.seek(0)
                error = err_file.read().decode("utf-8", errors="replace")[-1200:]
                raise RuntimeError(f"ffmpeg encode failed: {error}")
        if frames_written == 0:
            raise RuntimeError("No video frames were processed")
        return output_path


def _escape_filter_path(path: str) -> str:
    """Escape a path for FFmpeg's ASS filter on Windows and POSIX."""
    value = os.path.abspath(path).replace("\\", "/").replace(":", "\\:")
    value = value.replace("'", "'\\''")
    return "'" + value + "'"

