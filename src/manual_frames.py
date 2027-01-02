"""Manual video + webcam frame layout for Cut2Clip.

Stream clips usually carry two pictures in one source frame: the
game/main video and a facecam (webcam) box, often in a corner.
Auto-framing crops one subject; this editor lets Rayhan place
both frames by hand on the output canvas:

- **Output layout mode** -- drag/resize the main video frame and
  the webcam frame where they should sit in the finished clip
  (split top/bottom, picture-in-picture corners, full frame).
- **Source crop mode** -- drag/resize the rectangle each frame
  is cut from in the source, e.g. the facecam corner.

Every rectangle is stored as fractions (0..1) so the same layout
works for any source size and any output aspect. Re-rendering
composes the layout with one ffmpeg ``split``/``crop``/``scale``/
``overlay`` graph (see :func:`ffmpeg_filter_graph`), in the same
encode as effects and caption burn-in.

UI follows the Claymorphism theme (cream/peach/plum/pink) with
accessible names and 32px-minimum controls.
"""

from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen
from PySide6.QtWidgets import (QBoxLayout, QCheckBox, QComboBox,
                               QGridLayout, QHBoxLayout, QLabel,
                               QPushButton, QSizePolicy, QSpinBox,
                               QVBoxLayout, QWidget)

MIN_FRAC = 0.05  # smallest frame edge, fraction of the canvas

PRESETS: dict[str, str] = {
    "full": "Full frame (video only)",
    "split_top_bottom": "Split — video top, webcam bottom",
    "split_bottom_top": "Split — webcam top, video bottom",
    "pip_top_left": "PiP webcam — top left",
    "pip_top_right": "PiP webcam — top right",
    "pip_bottom_left": "PiP webcam — bottom left",
    "pip_bottom_right": "PiP webcam — bottom right",
    "side_by_side": "Side by side",
}

# Typical facecam spot in a stream source: top-right corner.
_DEFAULT_WEBCAM_SOURCE = (0.68, 0.02, 0.30, 0.38)


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(value)))


@dataclass
class FrameRect:
    """A rectangle as fractions of its canvas (source or output).

    Always clamped fully inside the canvas with a minimum edge,
    so a drag or a typed value can never push a frame off-screen
    or shrink it to nothing."""
    x: float = 0.0
    y: float = 0.0
    w: float = 1.0
    h: float = 1.0

    def __post_init__(self):
        self.w = _clamp(self.w, MIN_FRAC, 1.0)
        self.h = _clamp(self.h, MIN_FRAC, 1.0)
        self.x = _clamp(self.x, 0.0, 1.0 - self.w)
        self.y = _clamp(self.y, 0.0, 1.0 - self.h)

    @classmethod
    def from_dict(cls, d) -> "FrameRect":
        if not isinstance(d, dict):
            return cls()
        try:
            return cls(float(d.get("x", 0.0)), float(d.get("y", 0.0)),
                       float(d.get("w", 1.0)), float(d.get("h", 1.0)))
        except (TypeError, ValueError):
            return cls()


@dataclass
class FrameLayer:
    """One placed frame: where it is cut from (``source``) and
    where it lands in the output (``dest``), both fractional."""
    name: str                       # "video" or "webcam"
    enabled: bool = True
    source: FrameRect = field(default_factory=FrameRect)
    dest: FrameRect = field(default_factory=FrameRect)

    @classmethod
    def from_dict(cls, name: str, d) -> "FrameLayer":
        if not isinstance(d, dict):
            return cls(name)
        return cls(name, bool(d.get("enabled", True)),
                   FrameRect.from_dict(d.get("source")),
                   FrameRect.from_dict(d.get("dest")))


@dataclass
class ManualLayout:
    """The whole manual arrangement. ``enabled`` False means the
    normal auto-framing/keyframes path is used instead."""
    enabled: bool = False
    preset: str = "pip_bottom_right"
    video: FrameLayer = field(
        default_factory=lambda: FrameLayer("video"))
    webcam: FrameLayer = field(default_factory=lambda: FrameLayer(
        "webcam", True, FrameRect(*_DEFAULT_WEBCAM_SOURCE),
        FrameRect(0.62, 0.68, 0.34, 0.20)))

    def layer(self, name: str) -> FrameLayer:
        return self.webcam if name == "webcam" else self.video

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d) -> "ManualLayout":
        if not isinstance(d, dict):
            return cls()
        layout = cls(bool(d.get("enabled", False)),
                     str(d.get("preset", "pip_bottom_right")))
        layout.video = FrameLayer.from_dict("video", d.get("video"))
        layout.webcam = FrameLayer.from_dict("webcam", d.get("webcam"))
        if "webcam" not in d:
            layout.webcam = cls().webcam
        return layout


def apply_preset(layout: ManualLayout, preset: str) -> ManualLayout:
    """Return a copy of ``layout`` arranged by ``preset``.

    Source crops are preserved (the facecam stays where it was
    cut from); only the output placement and webcam on/off
    change. The result is enabled -- picking a preset is the
    user asking for the manual layout."""
    if preset not in PRESETS:
        raise ValueError(f"Unknown manual-frame preset {preset!r}; "
                         f"choose one of {', '.join(PRESETS)}")
    out = copy.deepcopy(layout)
    out.enabled = True
    out.preset = preset
    video, webcam = out.video, out.webcam
    video.enabled = True
    webcam.enabled = preset != "full"
    if preset == "full":
        video.dest = FrameRect(0, 0, 1, 1)
    elif preset == "split_top_bottom":
        video.dest = FrameRect(0, 0, 1, 0.55)
        webcam.dest = FrameRect(0, 0.55, 1, 0.45)
    elif preset == "split_bottom_top":
        webcam.dest = FrameRect(0, 0, 1, 0.45)
        video.dest = FrameRect(0, 0.45, 1, 0.55)
    elif preset == "side_by_side":
        video.dest = FrameRect(0, 0, 0.5, 1)
        webcam.dest = FrameRect(0.5, 0, 0.5, 1)
    else:  # picture-in-picture corners over a full video frame
        video.dest = FrameRect(0, 0, 1, 1)
        w, h, margin = 0.34, 0.20, 0.04
        x = margin if preset.endswith("left") else 1 - margin - w
        y = margin if "top" in preset else 1 - margin - h
        webcam.dest = FrameRect(x, y, w, h)
    return out


# ------------------------------------------------------------ ffmpeg graph

def _even_px(frac: float, total: int) -> int:
    """Fraction of ``total`` as an even pixel count (H.264 needs
    even dimensions), at least 2, never past the canvas."""
    px = int(round(frac * total / 2.0)) * 2
    return max(2, min(total if total % 2 == 0 else total - 1, px))


def _dest_px(rect: FrameRect, out_w: int, out_h: int):
    w = _even_px(rect.w, out_w)
    h = _even_px(rect.h, out_h)
    x = max(0, min(out_w - w, int(round(rect.x * out_w))))
    y = max(0, min(out_h - h, int(round(rect.y * out_h))))
    return x, y, w, h


def _crop_expr(rect: FrameRect) -> str:
    # floor(.../2)*2 keeps the crop even and inside the source
    # whatever the source size is.
    return (f"crop='floor(iw*{rect.w:.4f}/2)*2'"
            f":'floor(ih*{rect.h:.4f}/2)*2'"
            f":'floor(iw*{rect.x:.4f})'"
            f":'floor(ih*{rect.y:.4f})'")


def ffmpeg_filter_graph(layout: ManualLayout, out_w: int,
                        out_h: int) -> str:
    """filter_complex fragment composing the layout from ``[0:v]``
    into ``[vout]`` at ``out_w``x``out_h``.

    The source is split once, each frame is cropped from its
    source rectangle and scaled to its output rectangle, then
    overlaid (video first, webcam on top) over a black canvas so
    any uncovered output area is clean black, not smeared edges.
    """
    layers = [layout.video]
    if layout.webcam.enabled:
        layers.append(layout.webcam)
    parts: list[str] = []
    if len(layers) == 2:
        parts.append("[0:v]split=2[vin][win]")
        inputs = ["[vin]", "[win]"]
        labels = ["[main]", "[web]"]
    else:
        inputs = ["[0:v]"]
        labels = ["[main]"]
    for layer, src, label in zip(layers, inputs, labels):
        _x, _y, w, h = _dest_px(layer.dest, out_w, out_h)
        parts.append(f"{src}{_crop_expr(layer.source)},"
                     f"scale={w}:{h},setsar=1{label}")
    parts.append(f"color=c=black:s={out_w}x{out_h}[bg]")
    current = "[bg]"
    for i, (layer, label) in enumerate(zip(layers, labels)):
        x, y, _w, _h = _dest_px(layer.dest, out_w, out_h)
        target = "[vout]" if i == len(layers) - 1 else "[tmp]"
        shortest = ":shortest=1" if i == 0 else ""
        parts.append(f"{current}{label}overlay={x}:{y}{shortest}{target}")
        current = target
    return ";".join(parts)


# ------------------------------------------------------------ canvas widget

_VIDEO_COLOUR = QColor(194, 46, 99)    # primary pink
_WEBCAM_COLOUR = QColor(74, 44, 109)   # plum
_HANDLE = 9.0


class _FramesCanvas(QWidget):
    """Drag/resize surface for the two frames.

    Output mode draws the finished-clip canvas with each frame's
    picture inside its dest rectangle. Source mode draws the
    whole source frame with each frame's crop rectangle outlined.
    Either way: click selects, drag moves, corner handles resize,
    arrow keys nudge the selected frame."""

    changed = Signal()
    selection_changed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.layout_model = apply_preset(ManualLayout(),
                                         "pip_bottom_right")
        self.layout_model.enabled = False
        self.mode = "output"            # "output" | "source"
        self.aspect = 9 / 16            # output width / height
        self.frame_image: QImage | None = None
        self.selected = "webcam"
        self._drag: dict | None = None
        self.setMinimumSize(240, 320)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Expanding)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Manual frames canvas")
        self.setAccessibleDescription(
            "Drag the video and webcam frames to move them, drag "
            "a corner to resize, arrow keys nudge the selected "
            "frame.")

    # -- geometry -------------------------------------------------
    def output_rect(self) -> QRectF:
        """The canvas rectangle the fractions map onto, centred
        with the current mode's aspect."""
        aspect = self.aspect
        if self.mode == "source":
            if self.frame_image is not None and \
                    self.frame_image.height() > 0:
                aspect = (self.frame_image.width()
                          / self.frame_image.height())
            else:
                aspect = 16 / 9
        pad = 10.0
        avail_w = max(10.0, self.width() - 2 * pad)
        # Reserve the bottom strip for the mode caption.
        avail_h = max(10.0, self.height() - 2 * pad - 20)
        w = min(avail_w, avail_h * aspect)
        h = w / aspect
        return QRectF((self.width() - w) / 2,
                      (self.height() - 20 - h) / 2, w, h)

    def _rect_of(self, layer: FrameLayer) -> FrameRect:
        return layer.source if self.mode == "source" else layer.dest

    def _px_rect(self, rect: FrameRect) -> QRectF:
        canvas = self.output_rect()
        return QRectF(canvas.x() + rect.x * canvas.width(),
                      canvas.y() + rect.y * canvas.height(),
                      rect.w * canvas.width(),
                      rect.h * canvas.height())

    def _layers_top_first(self) -> list[FrameLayer]:
        layers = [self.layout_model.webcam, self.layout_model.video]
        return [layer for layer in layers if layer.enabled]

    # -- mouse ----------------------------------------------------
    def _hit(self, pos) -> tuple[str, str] | None:
        """(layer name, handle) at ``pos``; handle is a corner
        name or 'move'."""
        selected = self.layout_model.layer(self.selected)
        if selected.enabled:
            px = self._px_rect(self._rect_of(selected))
            corners = {"tl": px.topLeft(), "tr": px.topRight(),
                       "bl": px.bottomLeft(), "br": px.bottomRight()}
            for name, point in corners.items():
                if abs(pos.x() - point.x()) <= _HANDLE and \
                        abs(pos.y() - point.y()) <= _HANDLE:
                    return self.selected, name
        for layer in self._layers_top_first():
            if self._px_rect(self._rect_of(layer)).contains(pos):
                return layer.name, "move"
        return None

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            hit = self._hit(event.position())
            if hit is not None:
                name, handle = hit
                if name != self.selected:
                    self.selected = name
                    self.selection_changed.emit(name)
                rect = self._rect_of(self.layout_model.layer(name))
                self._drag = {"name": name, "handle": handle,
                              "start": event.position(),
                              "orig": FrameRect(rect.x, rect.y,
                                                rect.w, rect.h)}
                self.setFocus()
                self.update()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag is not None and \
                event.buttons() & Qt.MouseButton.LeftButton:
            canvas = self.output_rect()
            dx = (event.position().x() - self._drag["start"].x()) \
                / max(1.0, canvas.width())
            dy = (event.position().y() - self._drag["start"].y()) \
                / max(1.0, canvas.height())
            orig: FrameRect = self._drag["orig"]
            handle = self._drag["handle"]
            x, y, w, h = orig.x, orig.y, orig.w, orig.h
            if handle == "move":
                x, y = orig.x + dx, orig.y + dy
            else:
                if "l" in handle:
                    x = min(orig.x + dx, orig.x + orig.w - MIN_FRAC)
                    w = orig.w - (x - orig.x)
                if "r" in handle:
                    w = orig.w + dx
                if "t" in handle:
                    y = min(orig.y + dy, orig.y + orig.h - MIN_FRAC)
                    h = orig.h - (y - orig.y)
                if "b" in handle:
                    h = orig.h + dy
            layer = self.layout_model.layer(self._drag["name"])
            new = FrameRect(x, y, w, h)
            if self.mode == "source":
                layer.source = new
            else:
                layer.dest = new
            self.changed.emit()
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag = None
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        step = 0.01
        moves = {Qt.Key.Key_Left: (-step, 0), Qt.Key.Key_Right: (step, 0),
                 Qt.Key.Key_Up: (0, -step), Qt.Key.Key_Down: (0, step)}
        if event.key() in moves:
            dx, dy = moves[event.key()]
            layer = self.layout_model.layer(self.selected)
            rect = self._rect_of(layer)
            new = FrameRect(rect.x + dx, rect.y + dy, rect.w, rect.h)
            if self.mode == "source":
                layer.source = new
            else:
                layer.dest = new
            self.changed.emit()
            self.update()
            event.accept()
            return
        super().keyPressEvent(event)

    # -- painting -------------------------------------------------
    def _draw_frame_picture(self, painter: QPainter, layer: FrameLayer,
                            dest_px: QRectF) -> None:
        if self.frame_image is not None and \
                not self.frame_image.isNull():
            img = self.frame_image
            src = layer.source
            source_px = QRectF(src.x * img.width(),
                               src.y * img.height(),
                               src.w * img.width(),
                               src.h * img.height())
            painter.drawImage(dest_px, img, source_px)
        else:
            colour = QColor(255, 227, 208) if layer.name == "video" \
                else QColor(226, 214, 246)
            painter.fillRect(dest_px, colour)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(
            QPainter.RenderHint.SmoothPixmapTransform)
        # Clay panel behind everything.
        painter.setBrush(QColor(255, 247, 239))
        painter.setPen(QPen(QColor(255, 255, 255), 3))
        painter.drawRoundedRect(2, 2, self.width() - 4,
                                self.height() - 4, 18, 18)
        canvas = self.output_rect()
        painter.fillRect(canvas, QColor(43, 32, 54))
        if self.mode == "source" and self.frame_image is not None \
                and not self.frame_image.isNull():
            painter.drawImage(canvas, self.frame_image)
        # Video first, webcam on top -- same order as the render.
        for layer in (self.layout_model.video,
                      self.layout_model.webcam):
            if not layer.enabled:
                continue
            px = self._px_rect(self._rect_of(layer))
            if self.mode == "output":
                self._draw_frame_picture(painter, layer, px)
            else:
                tint = QColor(_VIDEO_COLOUR if layer.name == "video"
                              else _WEBCAM_COLOUR)
                tint.setAlpha(46)
                painter.fillRect(px, tint)
            colour = _VIDEO_COLOUR if layer.name == "video" \
                else _WEBCAM_COLOUR
            selected = layer.name == self.selected
            painter.setPen(QPen(colour, 3 if selected else 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(px)
            label = "VIDEO" if layer.name == "video" else "WEBCAM"
            painter.setFont(QFont("Nunito", 8, QFont.Weight.Bold))
            text_w = 64 if layer.name == "webcam" else 52
            chip = QRectF(px.x(), px.y(), text_w, 18)
            painter.fillRect(chip, colour)
            painter.setPen(QColor(255, 255, 255))
            painter.drawText(chip, Qt.AlignmentFlag.AlignCenter, label)
            if selected:
                painter.setBrush(QColor(255, 255, 255))
                painter.setPen(QPen(colour, 2))
                for point in (px.topLeft(), px.topRight(),
                              px.bottomLeft(), px.bottomRight()):
                    painter.drawRect(QRectF(
                        point.x() - _HANDLE / 2,
                        point.y() - _HANDLE / 2, _HANDLE, _HANDLE))
        painter.setPen(QColor(107, 85, 133))
        painter.setFont(QFont("Nunito", 8))
        caption = ("SOURCE — drag each crop rectangle"
                   if self.mode == "source"
                   else "OUTPUT — drag frames, corners resize")
        painter.drawText(QRectF(0, self.height() - 20,
                                self.width(), 16),
                         Qt.AlignmentFlag.AlignCenter, caption)
        painter.end()
        super().paintEvent(event)


# ------------------------------------------------------------ editor widget

class ManualFramesEditor(QWidget):
    """Review-step editor: canvas + preset/mode/layer controls +
    numeric X/Y/W/H for both the output placement and the source
    crop, and an Apply button that asks for a re-render."""

    layout_changed = Signal()
    apply_requested = Signal()

    # Below this editor width the canvas and controls stack
    # (canvas above, controls below) instead of sitting side by
    # side, so a narrow window never clips the Frame page.
    _STACK_BELOW = 640
    _STACKED_MIN_WIDTH = 360

    def __init__(self, parent=None):
        super().__init__(parent)
        self._syncing = False
        self._stacked = None
        self._spin_groups: list = []
        self.canvas = _FramesCanvas()
        # Near-opaque inputs/buttons with a lilac border, like the
        # keyframe editor: the theme's translucent white fill can
        # wash out white-on-white on the review panel.
        self.setStyleSheet(
            "QComboBox, QSpinBox {"
            " background: rgba(255, 255, 255, 0.88);"
            " border: 3px solid #E6E6FA; border-radius: 16px;"
            " padding: 8px 16px; color: #4A2C6D; }"
            "QComboBox:focus, QSpinBox:focus {"
            " border: 3px solid #C22E63; background: #FFFFFF; }"
            "QPushButton#secondary {"
            " background: rgba(255, 255, 255, 0.88);"
            " border: 3px solid #E6E6FA; border-radius: 16px;"
            " padding: 8px 16px; color: #4A2C6D;"
            " font-weight: 700; }"
            "QPushButton#secondary:hover { background: #FFFFFF; }"
            "QPushButton#secondary:pressed {"
            " background: #F3E8FF; }"
            "QPushButton#secondary:focus {"
            " border: 3px solid #4A2C6D; }")

        title = QLabel("Manual frames — video + webcam")
        title.setObjectName("chip")
        title.setWordWrap(True)
        title.setMinimumWidth(120)
        self._title = title
        self.enable_check = QCheckBox("Use manual frames")
        self.enable_check.setAccessibleName("Use manual frames")
        self.enable_check.setToolTip(
            "Place the main video frame and the webcam frame by "
            "hand instead of auto-framing. Apply re-renders the "
            "selected clip with this layout.")
        header = QHBoxLayout()
        header.setSpacing(8)
        header.addWidget(title)
        header.addStretch()
        header.addWidget(self.enable_check)

        hint = QLabel(
            "Drag a frame to move it, drag a corner to resize. "
            "Source crop mode picks where each frame is cut from "
            "(e.g. the facecam corner).")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        # Wrapping text must not force a wide minimum.
        hint.setMinimumWidth(0)
        hint.setSizePolicy(QSizePolicy.Policy.Ignored,
                           QSizePolicy.Policy.Preferred)

        controls = QVBoxLayout()
        controls.setSpacing(8)

        self.preset_combo = QComboBox()
        self.preset_combo.setAccessibleName("Manual frame preset")
        for key, label in PRESETS.items():
            self.preset_combo.addItem(label, key)
        self.preset_combo.setCurrentIndex(
            self.preset_combo.findData("pip_bottom_right"))
        self.preset_combo.setMinimumHeight(32)
        controls.addWidget(QLabel("Preset:"))
        controls.addWidget(self.preset_combo)

        self.mode_combo = QComboBox()
        self.mode_combo.setAccessibleName("Manual frames edit mode")
        self.mode_combo.addItem("Output layout", "output")
        self.mode_combo.addItem("Source crop", "source")
        self.mode_combo.setMinimumHeight(32)
        controls.addWidget(QLabel("Edit:"))
        controls.addWidget(self.mode_combo)

        self.layer_combo = QComboBox()
        self.layer_combo.setAccessibleName("Manual frame layer")
        self.layer_combo.addItem("Video frame", "video")
        self.layer_combo.addItem("Webcam frame", "webcam")
        self.layer_combo.setCurrentIndex(
            self.layer_combo.findData("webcam"))
        self.layer_combo.setMinimumHeight(32)
        controls.addWidget(QLabel("Frame:"))
        controls.addWidget(self.layer_combo)

        # Long preset labels must not force the editor wide; the
        # combo shrinks (text elides) in a narrow window instead.
        for combo in (self.preset_combo, self.mode_combo,
                      self.layer_combo):
            combo.setMinimumContentsLength(12)
            combo.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy
                .AdjustToMinimumContentsLengthWithIcon)

        self.webcam_check = QCheckBox("Show webcam frame")
        self.webcam_check.setChecked(True)
        self.webcam_check.setAccessibleName("Show webcam frame")
        controls.addWidget(self.webcam_check)

        self.dest_x, self.dest_y, self.dest_w, self.dest_h = \
            self._spin_group(controls, "Output position (%)")
        self.src_x, self.src_y, self.src_w, self.src_h = \
            self._spin_group(controls, "Source crop (%)")

        self.apply_button = QPushButton("Apply to re-render")
        self.apply_button.setAccessibleName(
            "Apply manual frames to re-render")
        self.apply_button.setMinimumHeight(36)
        # Own style, like the keyframe Apply: the theme primary
        # rule alone can wash out to white-on-cream.
        self.apply_button.setStyleSheet(
            "QPushButton { background: #C22E63; color: white; "
            "border: 3px solid white; border-radius: 14px; "
            "font-weight: bold; padding: 6px 14px; }"
            "QPushButton:hover { background: #A82556; }"
            "QPushButton:pressed { background: #8E1E49; }"
            "QPushButton:disabled { background: #E8A7C0; }")
        self.reset_button = QPushButton("Reset")
        self.reset_button.setObjectName("secondary")
        self.reset_button.setMinimumHeight(32)
        controls.addWidget(self.apply_button)
        controls.addWidget(self.reset_button)
        controls.addStretch()

        self._body_layout = QBoxLayout(
            QBoxLayout.Direction.LeftToRight)
        self._body_layout.setSpacing(16)
        self._body_layout.addWidget(self.canvas, 1)
        self._side = QWidget()
        self._side.setLayout(controls)
        self._side.setMinimumWidth(300)
        self._side.setMaximumWidth(330)
        self._body_layout.addWidget(self._side)

        root = QVBoxLayout(self)
        root.setSpacing(8)
        root.setContentsMargins(0, 0, 0, 0)
        root.addLayout(header)
        root.addWidget(hint)
        root.addLayout(self._body_layout)
        self._update_direction()

        self.preset_combo.currentIndexChanged.connect(
            self._on_preset)
        self.mode_combo.currentIndexChanged.connect(self._on_mode)
        self.layer_combo.currentIndexChanged.connect(
            self._on_layer_combo)
        self.webcam_check.toggled.connect(self._on_webcam_toggled)
        self.enable_check.toggled.connect(
            lambda _on: self.layout_changed.emit())
        for spin in (self.dest_x, self.dest_y, self.dest_w,
                     self.dest_h, self.src_x, self.src_y,
                     self.src_w, self.src_h):
            spin.valueChanged.connect(self._on_spins)
        self.canvas.changed.connect(self._on_canvas_changed)
        self.canvas.selection_changed.connect(
            self._on_canvas_selection)
        self.apply_button.clicked.connect(self._on_apply)
        self.reset_button.clicked.connect(self._on_reset)
        self._sync_controls()

    def _spin_group(self, layout: QVBoxLayout, label: str):
        layout.addWidget(QLabel(label))
        grid = QGridLayout()
        grid.setSpacing(8)
        pairs = []
        spins = []
        for name in ("X", "Y", "W", "H"):
            spin = QSpinBox()
            spin.setRange(0, 100)
            spin.setMinimumHeight(32)
            spin.setMinimumWidth(56)
            spin.setAccessibleName(f"{label} {name}")
            pairs.append((QLabel(name), spin))
            spins.append(spin)
        self._spin_groups.append((grid, pairs))
        layout.addLayout(grid)
        return spins

    def _layout_spin_groups(self, stacked: bool) -> None:
        """X/Y/W/H in one row wide, 2x2 when stacked narrow."""
        for grid, pairs in self._spin_groups:
            for label, spin in pairs:
                grid.removeWidget(label)
                grid.removeWidget(spin)
            for i, (label, spin) in enumerate(pairs):
                if stacked:
                    row, col = divmod(i, 2)
                else:
                    row, col = 0, i
                grid.addWidget(label, row, col * 2)
                grid.addWidget(spin, row, col * 2 + 1)
            grid.setColumnStretch(1, 1)
            grid.setColumnStretch(3, 1)
            grid.setColumnStretch(5, 0 if stacked else 1)
            grid.setColumnStretch(7, 0 if stacked else 1)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt naming
        super().resizeEvent(event)
        self._update_direction()

    def _update_direction(self) -> None:
        """Stack canvas above controls in a narrow editor."""
        if not hasattr(self, "_body_layout"):
            return
        stacked = self.width() < self._STACK_BELOW
        direction = (QBoxLayout.Direction.TopToBottom if stacked
                     else QBoxLayout.Direction.LeftToRight)
        if self._body_layout.direction() != direction:
            self._body_layout.setDirection(direction)
        if self._stacked != stacked:
            self._stacked = stacked
            if stacked:
                self._side.setMinimumWidth(0)
                self._side.setMaximumWidth(16777215)
                self.canvas.setMinimumHeight(400)
                self._title.setMinimumWidth(120)
            else:
                self._side.setMinimumWidth(300)
                self._side.setMaximumWidth(330)
                self.canvas.setMinimumHeight(320)
                # Keep the chip on one line when there is room.
                self._title.setMinimumWidth(280)
            self._layout_spin_groups(stacked)
            self.updateGeometry()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt naming
        # Report the stacked width even while wide, so the page
        # layout is allowed to shrink the editor into stacking
        # instead of clipping at the side-by-side minimum.
        hint = super().minimumSizeHint()
        return QSize(min(hint.width(), self._STACKED_MIN_WIDTH),
                     hint.height())

    # -- public API ------------------------------------------------
    @property
    def selected_layer(self) -> str:
        return self.canvas.selected

    def layout(self) -> ManualLayout:
        """Current layout; ``enabled`` follows the checkbox."""
        out = copy.deepcopy(self.canvas.layout_model)
        out.enabled = self.enable_check.isChecked()
        return out

    def set_layout(self, layout: ManualLayout) -> None:
        self.canvas.layout_model = copy.deepcopy(layout)
        self._syncing = True
        try:
            self.enable_check.setChecked(layout.enabled)
            index = self.preset_combo.findData(layout.preset)
            if index >= 0:
                self.preset_combo.setCurrentIndex(index)
        finally:
            self._syncing = False
        self._sync_controls()
        self.canvas.update()

    def set_frame_image(self, image) -> None:
        if image is not None and not image.isNull():
            self.canvas.frame_image = image
            self.canvas.update()

    def set_aspect(self, aspect: float) -> None:
        self.canvas.aspect = max(0.2, float(aspect))
        self.canvas.update()

    def set_can_apply(self, can: bool) -> None:
        self.apply_button.setEnabled(bool(can))

    # -- sync ------------------------------------------------------
    def _sync_controls(self) -> None:
        self._syncing = True
        try:
            layer = self.canvas.layout_model.layer(
                self.canvas.selected)
            for spin, value in zip(
                    (self.dest_x, self.dest_y,
                     self.dest_w, self.dest_h),
                    (layer.dest.x, layer.dest.y,
                     layer.dest.w, layer.dest.h)):
                spin.setValue(int(round(value * 100)))
            for spin, value in zip(
                    (self.src_x, self.src_y, self.src_w, self.src_h),
                    (layer.source.x, layer.source.y,
                     layer.source.w, layer.source.h)):
                spin.setValue(int(round(value * 100)))
            self.webcam_check.setChecked(
                self.canvas.layout_model.webcam.enabled)
            index = self.layer_combo.findData(self.canvas.selected)
            if index >= 0:
                self.layer_combo.setCurrentIndex(index)
        finally:
            self._syncing = False

    # -- handlers --------------------------------------------------
    def _on_preset(self, _index: int) -> None:
        if self._syncing:
            return
        preset = self.preset_combo.currentData()
        self.canvas.layout_model = apply_preset(
            self.canvas.layout_model, preset)
        # Picking a preset means "use this layout".
        self.enable_check.setChecked(True)
        self._sync_controls()
        self.canvas.update()
        self.layout_changed.emit()

    def _on_mode(self, _index: int) -> None:
        self.canvas.mode = self.mode_combo.currentData()
        self.canvas.update()

    def _on_layer_combo(self, _index: int) -> None:
        if self._syncing:
            return
        self.canvas.selected = self.layer_combo.currentData()
        self._sync_controls()
        self.canvas.update()

    def _on_webcam_toggled(self, on: bool) -> None:
        if self._syncing:
            return
        self.canvas.layout_model.webcam.enabled = bool(on)
        if on:
            self.canvas.selected = "webcam"
        self._sync_controls()
        self.canvas.update()
        self.layout_changed.emit()

    def _on_spins(self, _value: int) -> None:
        if self._syncing:
            return
        layer = self.canvas.layout_model.layer(self.canvas.selected)
        layer.dest = FrameRect(self.dest_x.value() / 100,
                               self.dest_y.value() / 100,
                               self.dest_w.value() / 100,
                               self.dest_h.value() / 100)
        layer.source = FrameRect(self.src_x.value() / 100,
                                 self.src_y.value() / 100,
                                 self.src_w.value() / 100,
                                 self.src_h.value() / 100)
        self.canvas.update()
        self.layout_changed.emit()

    def _on_canvas_changed(self) -> None:
        self._sync_controls()
        self.layout_changed.emit()

    def _on_canvas_selection(self, name: str) -> None:
        self._sync_controls()

    def _on_apply(self) -> None:
        self.enable_check.setChecked(True)
        self.apply_requested.emit()

    def _on_reset(self) -> None:
        preset = self.preset_combo.currentData() or "pip_bottom_right"
        fresh = apply_preset(ManualLayout(), preset)
        fresh.enabled = self.enable_check.isChecked()
        self.canvas.layout_model = fresh
        self._sync_controls()
        self.canvas.update()
        self.layout_changed.emit()
