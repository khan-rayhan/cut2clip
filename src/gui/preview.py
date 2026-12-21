"""In-app clip preview for the review step.

Plays a finished clip with play/pause and a seek bar. It uses
``QMediaPlayer`` + ``QVideoSink`` (verified working in this PySide6
6.12.0, including offscreen: frames decode headless) and paints the
latest frame by hand, so the preview shows on a real display and in
a screenshot alike. Audio goes through ``QAudioOutput`` (silent in
this VM, where the audio backend is missing; normal on Windows).

If the player reports an error for a clip, the preview falls back
to a strip of three frames extracted with FFmpeg (25/50/75%),
so a broken clip still shows something instead of black.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QPushButton, QSlider,
                               QVBoxLayout, QWidget)


def _fmt_ms(milliseconds: int) -> str:
    seconds = max(0, int(milliseconds) // 1000)
    m, s = divmod(seconds, 60)
    return f"{m:02d}:{s:02d}"


class _VideoArea(QWidget):
    """Paints the latest decoded frame, letterboxed on black.

    Dragging horizontally sets a reframing keyframe: on release
    ``drag_callback`` is called with the drag as a fraction of the
    area width (drag right = pan the crop left). Small movements
    (a click) are ignored."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._image: QImage | None = None
        self._placeholder = "Select a finished clip to preview."
        self.drag_callback = None  # set by ClipPreview
        self._drag_start_x: int | None = None
        self.setMinimumHeight(240)
        self.setAccessibleName("Clip preview")
        self.setAccessibleDescription(self._placeholder)

    def set_placeholder(self, text: str) -> None:
        self._placeholder = text
        self.setAccessibleDescription(text)
        self.update()

    def set_frame(self, image: QImage | None) -> None:
        self._image = image
        self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt naming
        self._drag_start_x = event.position().x()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt naming
        start = self._drag_start_x
        self._drag_start_x = None
        if (start is not None and self.drag_callback is not None
                and abs(event.position().x() - start) > 5):
            width = max(1, self.width())
            self.drag_callback((event.position().x() - start) / width)
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt naming
        painter = QPainter(self)
        painter.fillRect(self.rect(), Qt.GlobalColor.black)
        if self._image is not None and not self._image.isNull():
            scaled = self._image.scaled(
                self.size(), Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation)
            x = (self.width() - scaled.width()) // 2
            y = (self.height() - scaled.height()) // 2
            painter.drawImage(x, y, scaled)
        else:
            painter.setPen(QColor("#FFFFFF"))
            painter.drawText(
                self.rect().adjusted(24, 24, -24, -24),
                Qt.AlignmentFlag.AlignCenter,
                self._placeholder)
        super().paintEvent(event)


def _thumbnail_strip(path: str, width: int = 320) -> QPixmap | None:
    """Three frames (25/50/75% through the clip) side by side, or
    None when FFmpeg cannot read the file."""
    import cv2

    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        return None
    count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    frames: list[QPixmap] = []
    try:
        for frac in (0.25, 0.5, 0.75):
            cap.set(cv2.CAP_PROP_POS_FRAMES,
                    min(count - 1, int(count * frac)))
            ok, frame = cap.read()
            if not ok:
                continue
            h, w = frame.shape[:2]
            scale = width / max(1, w)
            small = cv2.resize(frame, (width, max(1, int(h * scale))))
            rgb = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
            image = QImage(rgb.data, rgb.shape[1], rgb.shape[0],
                           rgb.strides[0], QImage.Format.Format_RGB888)
            frames.append(QPixmap.fromImage(image.copy()))
    finally:
        cap.release()
    if not frames:
        return None
    height = max(p.height() for p in frames)
    strip = QPixmap(sum(p.width() for p in frames), height)
    strip.fill(Qt.GlobalColor.black)
    painter = QPainter(strip)
    x = 0
    for p in frames:
        painter.drawPixmap(x, 0, p)
        x += p.width()
    painter.end()
    return strip


class _KeyframeStrip(QWidget):
    """A thin strip under the seek bar with one black tick per
    keyframe, positioned by time. Empty (and hidden by the lack of
    ticks) when there are no keyframes."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._times: list[float] = []
        self._duration_ms = 0
        self.setFixedHeight(12)

    def set_keyframes(self, times, duration_ms: int) -> None:
        self._times = [float(t) for t in times]
        self._duration_ms = max(0, int(duration_ms))
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt naming
        painter = QPainter(self)
        if self._times and self._duration_ms > 0:
            tick = QColor("#111111")
            for t in self._times:
                x = int(t * 1000 / self._duration_ms * self.width())
                painter.fillRect(max(0, x - 1), 1, 3, self.height() - 2,
                                 tick)
        super().paintEvent(event)


class ClipPreview(QWidget):
    """A clip player: video area, play/pause, seek bar, time label.

    ``on_drag`` (callable, set by the main window) receives the
    horizontal drag on the video as a fraction of the area width;
    ``set_keyframes`` draws the keyframe markers on the strip."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._path: str | None = None
        self._duration_ms = 0
        self._fallback = False
        self._keyframes: list = []
        self.on_drag = None  # set by the main window: dx fraction
        self.on_frame = None  # set by main window: QImage per frame

        self._area = _VideoArea(self)
        self._area.drag_callback = self._on_area_drag
        self._strip_label = QLabel(self)
        self._strip_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._strip_label.setVisible(False)
        self._strip_label.setMinimumHeight(240)
        self._strip_label.setText("No preview yet — select a finished clip.")

        self._play_button = QPushButton("Play")
        self._play_button.setAccessibleName("Play or pause preview")
        self._play_button.setObjectName("secondary")
        self._play_button.setEnabled(False)
        self._play_button.clicked.connect(self._on_play_toggle)
        self._seek = QSlider(Qt.Orientation.Horizontal)
        self._seek.setAccessibleName("Preview seek bar")
        self._seek.setMinimumHeight(28)
        self._seek.setRange(0, 0)
        self._seek.setEnabled(False)
        self._seek.sliderMoved.connect(self._on_seek)
        self._time_label = QLabel("00:00 / 00:00")
        self._time_label.setObjectName("muted")

        controls = QHBoxLayout()
        controls.setSpacing(8)
        controls.addWidget(self._play_button)
        controls.addWidget(self._seek, 1)
        controls.addWidget(self._time_label)

        self._strip = _KeyframeStrip(self)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self._area)
        layout.addWidget(self._strip_label)
        layout.addLayout(controls)
        layout.addWidget(self._strip)

        self._player = QMediaPlayer(self)
        self._sink = QVideoSink(self)
        self._player.setVideoSink(self._sink)
        try:
            self._audio = QAudioOutput(self)
            self._player.setAudioOutput(self._audio)
        except Exception:
            self._audio = None  # no audio backend: video still plays
        self._sink.videoFrameChanged.connect(self._on_frame)
        self._player.durationChanged.connect(self._on_duration)
        self._player.positionChanged.connect(self._on_position)
        self._player.playbackStateChanged.connect(self._on_state)
        self._player.errorOccurred.connect(self._on_error)

    # ------------------------------------------------------------ public

    @property
    def path(self) -> str | None:
        return self._path

    @property
    def position_s(self) -> float:
        """Current playback position in clip-relative seconds."""
        return self._player.position() / 1000.0

    @property
    def duration_s(self) -> float:
        return self._duration_ms / 1000.0

    def set_keyframes(self, keyframes) -> None:
        """Draw the keyframe markers on the strip."""
        self._keyframes = list(keyframes)
        self._strip.set_keyframes([kf[0] for kf in self._keyframes],
                                  self._duration_ms)

    def load(self, path: str) -> None:
        """Show *path* and start playing it from the start."""
        self.stop()
        self._path = path
        self._fallback = False
        self._area.set_placeholder("Loading clip preview…")
        self._strip_label.setVisible(False)
        self._area.setVisible(True)
        self._area.set_frame(None)
        self.set_keyframes([])
        self._seek.setRange(0, 0)
        self._seek.setValue(0)
        self._time_label.setText("00:00 / 00:00")
        self._play_button.setEnabled(True)
        self._seek.setEnabled(True)
        self._player.setSource(QUrl.fromLocalFile(path))
        self._player.play()

    def clear(self) -> None:
        """Return to the helpful empty state after selection is cleared."""
        self.stop()
        self._path = None
        self._duration_ms = 0
        self._fallback = False
        self._area.set_frame(None)
        self._area.set_placeholder("Select a finished clip to preview.")
        self._area.setVisible(True)
        self._strip_label.setPixmap(QPixmap())
        self._strip_label.setText(
            "No preview yet — select a finished clip.")
        self._strip_label.setVisible(False)
        self._seek.setRange(0, 0)
        self._seek.setValue(0)
        self._seek.setEnabled(False)
        self._play_button.setEnabled(False)
        self._time_label.setText("00:00 / 00:00")
        self.set_keyframes([])

    def stop(self) -> None:
        self._player.stop()
        self._play_button.setText("Play")

    def pause(self) -> None:
        """Pause playback, keeping the current frame visible."""
        if self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self._player.pause()
        self._play_button.setText("Play")

    def play(self) -> None:
        """Resume playback from the current position."""
        if self.path:
            self._player.play()
            self._play_button.setText("Pause")

    # ------------------------------------------------------------ slots

    def _on_frame(self, frame) -> None:
        if frame.isValid():
            image = frame.toImage()
            self._area.set_frame(image)
            if self.on_frame is not None:
                self.on_frame(image)

    def _on_duration(self, duration_ms: int) -> None:
        self._duration_ms = duration_ms
        self._seek.setRange(0, max(0, duration_ms))
        self._strip.set_keyframes([kf[0] for kf in self._keyframes],
                                  self._duration_ms)
        self._update_time()

    def _on_area_drag(self, dx_frac: float) -> None:
        """A horizontal drag on the video: hand it to the main
        window, which turns it into a keyframe at the playhead."""
        if self.on_drag is not None:
            self.on_drag(dx_frac)

    def _on_position(self, position_ms: int) -> None:
        if not self._seek.isSliderDown():
            self._seek.setValue(position_ms)
        self._update_time(position_ms)

    def _on_state(self, state) -> None:
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        self._play_button.setText("Pause" if playing else "Play")

    def _on_play_toggle(self) -> None:
        if self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self._player.pause()
        else:
            self._player.play()

    def _on_seek(self, position_ms: int) -> None:
        self._player.setPosition(position_ms)
        self._update_time(position_ms)

    def _on_error(self, _error, _message: str) -> None:
        """The player cannot play this clip: fall back to a strip
        of frames so the review still shows what is in it."""
        if self._fallback or not self._path:
            return
        self._fallback = True
        self.stop()
        strip = _thumbnail_strip(self._path)
        self._area.setVisible(False)
        self._strip_label.setVisible(True)
        if strip is not None:
            self._strip_label.setPixmap(strip)
            self._strip_label.setText("")
        else:
            self._strip_label.setText(
                "Preview unavailable for this clip — "
                "double-click it to open externally.")
        self._play_button.setEnabled(False)
        self._seek.setEnabled(False)

    def _update_time(self, position_ms: int | None = None) -> None:
        pos = (self._player.position() if position_ms is None
               else position_ms)
        self._time_label.setText(
            f"{_fmt_ms(pos)} / {_fmt_ms(self._duration_ms)}")
