"""Keyframe visual editor for Cut2Clip.

Timeline + list + detail controls for the Review step's reframing
keyframes. Each keyframe carries time, X/Y shift, zoom, an easing
mode for the move into it, and a hold duration; the editor can
add, edit, duplicate, delete and reset keyframes, preview the
interpolated framing at any time, and ask the main window to
apply the set to a re-render. Keyframes are the same points
``src.keyframes`` interpolates; the main window syncs this widget
with its keyframe list in both directions.

UI follows the Claymorphism theme (cream/peach/plum/pink) with
accessible names and 32px-minimum controls (UI/UX Pro Max
pyside6-qss guidance, ideas only).
"""

from __future__ import annotations

import json
import math
import sys
import time as _time
from dataclasses import asdict, dataclass
from typing import List

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QGuiApplication, QImage,
                           QLinearGradient,
                           QPainter, QPainterPath, QPen)
from PySide6.QtWidgets import (QBoxLayout, QComboBox, QDoubleSpinBox, QGridLayout,
                               QHBoxLayout, QLabel, QListWidget,
                               QPushButton, QSizePolicy, QSlider, QSpinBox,
                               QVBoxLayout, QWidget)

from .keyframes import (EASING_LABELS, EASING_MODES, clamp_easing,
                        clamp_hold, clamp_offset, clamp_zoom,
                        interpolate_framing, normalize_keyframe)
from .presets import _valid_name, config_dir


@dataclass
class KeyframePoint:
    time: float    # clip-relative seconds
    offset: float  # X shift, -1..1 fraction of crop width
    zoom: float    # >= 1
    y: float = 0.0            # Y shift, -1..1 fraction of crop height
    easing: str = "linear"    # mode of the move into this keyframe
    hold: float = 0.0         # seconds frozen before moving on

    def __post_init__(self):
        self.time = max(0.0, float(self.time))
        self.offset = clamp_offset(self.offset)
        self.zoom = clamp_zoom(self.zoom)
        self.y = clamp_offset(self.y)
        self.easing = clamp_easing(self.easing)
        self.hold = clamp_hold(self.hold)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "KeyframePoint":
        return cls(time=float(d.get("time", 0.0)),
                   offset=d.get("offset", 0.0),
                   zoom=d.get("zoom", 1.0),
                   y=d.get("y", 0.0),
                   easing=d.get("easing", "linear"),
                   hold=d.get("hold", 0.0))

    @classmethod
    def from_tuple(cls, values) -> "KeyframePoint":
        t, x, zoom, y, easing, hold = normalize_keyframe(values)
        return cls(t, x, zoom, y=y, easing=easing, hold=hold)

    def as_tuple(self) -> tuple:
        base = (round(float(self.time), 2), clamp_offset(self.offset),
                clamp_zoom(self.zoom))
        if self.y == 0.0 and self.easing == "linear" and \
                self.hold == 0.0:
            return base
        return base + (clamp_offset(self.y),
                       clamp_easing(self.easing),
                       clamp_hold(self.hold))

    def describe(self, index: int | None = None) -> str:
        prefix = f"#{index + 1}  " if index is not None else ""
        return (f"{prefix}{self.time:.1f}s  X {self.offset:+.0%}  "
                f"Y {self.y:+.0%}  Zoom {self.zoom:.0%}  "
                f"{EASING_LABELS[self.easing]}  Hold {self.hold:.1f}s")


class _TimelineCanvas(QWidget):
    """The drawn timeline strip; mouse events report clip times."""

    pressed = Signal(float, bool)   # time, ctrl held
    dragged = Signal(float)         # time
    released = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.keyframes: list[KeyframePoint] = []
        self.selected_index: int | None = None
        self.min_time = 0.0
        self.max_time = 40.0
        self.setMinimumHeight(60)
        self.setAccessibleName("Keyframe timeline")
        self.setAccessibleDescription(
            "Ctrl+click adds a keyframe, drag moves one, "
            "Delete removes the selected keyframe.")

    def time_from_x(self, x: float) -> float:
        if self.max_time <= self.min_time or self.width() <= 0:
            return self.min_time
        pad = 24.0
        ratio = max(0.0, min(1.0, (x - pad) / max(1.0, self.width() - 2 * pad)))
        return self.min_time + ratio * (self.max_time - self.min_time)

    def x_from_time(self, t: float) -> int:
        if self.max_time <= self.min_time:
            return 0
        ratio = (t - self.min_time) / (self.max_time - self.min_time)
        pad = 24
        return max(pad, min(self.width() - pad,
                            int(pad + ratio * (self.width() - 2 * pad))))

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if event.button() == Qt.MouseButton.LeftButton:
            self.pressed.emit(
                self.time_from_x(event.position().x()),
                bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier))
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if event.buttons() & Qt.MouseButton.LeftButton:
            self.dragged.emit(self.time_from_x(event.position().x()))
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self.released.emit()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        # Clay panel: peach fill (visible on white/cream too),
        # thick white border, soft radius.
        painter.setBrush(QColor(253, 227, 222))
        painter.setPen(QPen(QColor(255, 255, 255), 3))
        painter.drawRoundedRect(2, 2, w - 4, h - 4, 16, 16)
        painter.setFont(QFont("Nunito", 8))
        span = max(1.0, self.max_time - self.min_time)
        tick = 5.0 if span <= 60 else 10.0
        t = self.min_time
        while t <= self.max_time + 0.001:
            x = self.x_from_time(t)
            painter.setPen(QColor(196, 168, 214))
            painter.drawLine(x, 6, x, 14)
            painter.setPen(QColor(107, 85, 133))
            painter.drawText(x - 15, 15, 30, 12,
                             Qt.AlignmentFlag.AlignCenter, f"{t:.0f}s")
            t += tick
        mid = h // 2 + 2
        painter.setPen(QPen(QColor(237, 217, 231), 4))
        painter.drawLine(10, mid, w - 10, mid)
        if len(self.keyframes) > 1:
            painter.setPen(QPen(QColor(194, 46, 99), 3))
            points = [(self.x_from_time(k.time), mid)
                      for k in self.keyframes]
            for (x1, y1), (x2, y2) in zip(points, points[1:]):
                painter.drawLine(x1, y1, x2, y2)
        for i, kf in enumerate(self.keyframes):
            x = self.x_from_time(kf.time)
            selected = i == self.selected_index
            radius = 10 if selected else 8
            painter.setBrush(QColor(255, 150, 0) if selected
                             else QColor(194, 46, 99))
            painter.setPen(QPen(QColor(74, 44, 109) if selected
                                else QColor(255, 255, 255),
                                3 if selected else 2))
            painter.drawEllipse(x - radius, mid - radius,
                                radius * 2, radius * 2)
            painter.setPen(QColor(74, 44, 109))
            painter.drawText(x - 24, mid + 12, 48, 12,
                             Qt.AlignmentFlag.AlignCenter, f"{kf.time:.1f}s")
        painter.end()
        super().paintEvent(event)


def framing_rect(src_w, src_h, aspect, x, y, zoom):
    """Crop rectangle (x, y, w, h) in source pixels for a framing.

    ``aspect`` is crop width/height; ``x``/``y`` shift the crop
    centre by that fraction of the crop size; ``zoom`` shrinks
    the crop. The rectangle is always clamped inside the source.
    """
    src_w, src_h = max(1.0, float(src_w)), max(1.0, float(src_h))
    aspect = max(0.05, float(aspect))
    if src_w / src_h > aspect:
        crop_h = src_h
        crop_w = crop_h * aspect
    else:
        crop_w = src_w
        crop_h = crop_w / aspect
    zoom = clamp_zoom(zoom)
    crop_w /= zoom
    crop_h /= zoom
    cx = src_w / 2.0 + clamp_offset(x) * crop_w
    cy = src_h / 2.0 + clamp_offset(y) * crop_h
    rx = max(0.0, min(src_w - crop_w, cx - crop_w / 2.0))
    ry = max(0.0, min(src_h - crop_h, cy - crop_h / 2.0))
    return rx, ry, crop_w, crop_h


class _LivePreviewCanvas(QWidget):
    """Current clip frame with the framing crop drawn over it.

    Shows the whole source frame letterboxed, dims everything
    outside the crop rectangle and outlines the crop in pink, so
    X/Y/zoom edits are visible the moment they are made. With no
    clip loaded it draws a placeholder scene instead.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._image: QImage | None = None
        self.framing = (0.0, 0.0, 1.0)  # x, y, zoom
        self.aspect = 9.0 / 16.0
        self.time = 0.0
        self.setMinimumSize(280, 320)
        self.setAccessibleName("Keyframe live preview")
        self.setAccessibleDescription(
            "Clip frame with the current framing crop outlined; "
            "updates as keyframes are edited.")

    @property
    def has_frame(self) -> bool:
        return self._image is not None and not self._image.isNull()

    def set_frame(self, image) -> None:
        self._image = image
        self.update()

    def set_framing(self, x, y, zoom, time) -> None:
        self.framing = (float(x), float(y), float(zoom))
        self.time = float(time)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        """Clean panel: Source, then Output, nothing else.

        One small-caps label per stage, the framing values muted
        beside Output, no borders, crosshair or helper text --
        the transport row under the panel owns play/scrub/time.
        """
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        x, y, zoom = self.framing
        # Soft glass layer inside the lilac preview panel:
        # translucent white fill, white highlight border.
        painter.setBrush(QColor(255, 255, 255, 90))
        painter.setPen(QPen(QColor(255, 255, 255), 3))
        painter.drawRoundedRect(2, 2, w - 4, h - 4, 20, 20)

        margin = 16
        box_w = w - 2 * margin
        label_h = 18
        gap = 14

        def label(text, top, right=""):
            painter.setPen(QColor(139, 116, 168))
            painter.setFont(QFont("Nunito", 8, QFont.Weight.Bold))
            painter.drawText(margin, top, box_w, label_h,
                             Qt.AlignmentFlag.AlignLeft
                             | Qt.AlignmentFlag.AlignVCenter, text)
            if right:
                painter.setFont(QFont("Nunito", 8))
                painter.drawText(margin, top, box_w, label_h,
                                 Qt.AlignmentFlag.AlignRight
                                 | Qt.AlignmentFlag.AlignVCenter, right)

        def rounded_clip(rect, radius=12):
            path = QPainterPath()
            path.addRoundedRect(rect, radius, radius)
            painter.setClipPath(path)

        # --- Source -------------------------------------------------
        label("SOURCE", 10, f"{self.time:.1f}s")
        box_h = int(box_w * 9 / 16)
        box = QRectF(margin, 10 + label_h + 4, box_w, box_h)
        painter.save()
        rounded_clip(box)
        if self.has_frame:
            painter.drawImage(box, self._image)
            src_w, src_h = self._image.width(), self._image.height()
        else:
            grad = QLinearGradient(box.topLeft(), box.bottomRight())
            grad.setColorAt(0.0, QColor(255, 214, 196))
            grad.setColorAt(0.55, QColor(196, 168, 214))
            grad.setColorAt(1.0, QColor(107, 85, 133))
            painter.fillRect(box, grad)
            painter.setBrush(QColor(255, 247, 239, 170))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(box.center().x() - 30,
                                box.center().y() - 46, 60, 60)
            painter.setBrush(QColor(194, 46, 99, 200))
            painter.drawRoundedRect(box.center().x() - 46,
                                    box.center().y() + 20, 92, 56,
                                    22, 22)
            src_w, src_h = 1920, 1080
        rx, ry, rw, rh = framing_rect(src_w, src_h, self.aspect,
                                      x, y, zoom)
        crop = QRectF(box.x() + rx / src_w * box.width(),
                      box.y() + ry / src_h * box.height(),
                      rw / src_w * box.width(),
                      rh / src_h * box.height())
        # Dim outside the crop; one clean pink outline.
        painter.setBrush(QColor(30, 16, 48, 120))
        painter.setPen(Qt.PenStyle.NoPen)
        for rect in (QRectF(box.x(), box.y(), box.width(),
                            crop.y() - box.y()),
                     QRectF(box.x(), crop.bottom(), box.width(),
                            box.bottom() - crop.bottom()),
                     QRectF(box.x(), crop.y(), crop.x() - box.x(),
                            crop.height()),
                     QRectF(crop.right(), crop.y(),
                            box.right() - crop.right(),
                            crop.height())):
            if rect.width() > 0 and rect.height() > 0:
                painter.drawRect(rect)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(194, 46, 99), 2.5))
        painter.drawRoundedRect(crop, 8, 8)
        painter.restore()

        # --- Output -------------------------------------------------
        out_label_top = int(box.bottom()) + gap
        label("OUTPUT", out_label_top,
              f"X {x:+.0%}  Y {y:+.0%}  {zoom:.0%}")
        out_top = out_label_top + label_h + 4
        avail_h = max(60, h - out_top - margin)
        out_w = min(box_w, int(avail_h * self.aspect))
        out_h = int(out_w / self.aspect)
        out = QRectF((w - out_w) / 2, out_top, out_w, out_h)
        painter.save()
        rounded_clip(out, 14)
        if self.has_frame:
            painter.drawImage(out, self._image,
                              QRectF(rx, ry, rw, rh))
        else:
            grad = QLinearGradient(out.topLeft(), out.bottomRight())
            grad.setColorAt(0.0, QColor(255, 214, 196))
            grad.setColorAt(1.0, QColor(194, 46, 99))
            painter.fillRect(out, grad)
        painter.restore()
        painter.end()
        super().paintEvent(event)



def _spin(minimum, maximum, value, suffix, name, step=1.0,
          decimals=0):
    spin = QDoubleSpinBox() if decimals else QSpinBox()
    spin.setRange(minimum, maximum)
    spin.setValue(value)
    spin.setSingleStep(step)
    if decimals:
        spin.setDecimals(decimals)
    spin.setSuffix(suffix)
    spin.setMinimumHeight(36)
    spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
    spin.setAccessibleName(name)
    return spin


class TimelineWidget(QWidget):
    """Keyframe editor: timeline, list, details, preview, apply."""

    keyframe_changed = Signal(object)
    keyframe_added = Signal(object)
    keyframe_removed = Signal(float)
    keyframes_changed = Signal(list)  # list[KeyframePoint], any edit
    selection_changed = Signal(object)
    apply_requested = Signal()

    def __init__(self, keyframes: List[KeyframePoint] | None = None,
                 min_time: float = 0.0, max_time: float = 40.0,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self._keyframes: list[KeyframePoint] = []
        self._min_time = float(min_time)
        self._max_time = max(float(max_time), float(min_time) + 1.0)
        self._selected_index: int | None = None
        self._dragging = False
        self._syncing = False
        self._undo_stack: list = []
        self._redo_stack: list = []
        self._copied: KeyframePoint | None = None
        self._last_detail_push = 0.0
        # Values a Ctrl+click / Add is created with; the main
        # window keeps X/Zoom at the Shift/Zoom slider values.
        self.default_offset = 0.0
        self.default_zoom = 1.0
        self.default_y = 0.0
        self.default_easing = "smooth"
        self.default_hold = 0.0
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Keyframe editor")
        self.setMinimumSize(0, 0)
        # Scoped surfaces: the app theme's translucent white
        # secondary/input fills (rgba white 0.55/0.62, white
        # border) vanish on the white review panel, leaving
        # floating text and detached stepper arrows. Inside the
        # editor use near-opaque white with a lilac-white border
        # so every control reads as a clay pill on any panel.
        self.setStyleSheet(
            "QPushButton#secondary {"
            " background: rgba(255, 255, 255, 0.88);"
            " border: 3px solid #E6E6FA; border-radius: 18px;"
            " padding: 8px 8px; color: #4A2C6D; font-weight: 700; }"
            "QPushButton#secondary:hover { background: #FFFFFF;"
            " border-color: #FFFFFF; }"
            "QPushButton#secondary:pressed { background: #F3E8FF; }"
            "QPushButton#secondary:focus {"
            " border: 3px solid #4A2C6D; }"
            "QPushButton#secondary:disabled {"
            " background: rgba(255, 255, 255, 0.55);"
            " border-color: rgba(230, 230, 250, 0.55);"
            " color: #6B5585; }"
            "QSpinBox, QDoubleSpinBox, QComboBox {"
            " background: rgba(255, 255, 255, 0.92);"
            " border: 3px solid #E6E6FA; border-radius: 16px;"
            " padding: 8px 8px 8px 16px; color: #4A2C6D; }"
            "QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {"
            " border: 3px solid #C22E63; background: #FFFFFF; }")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(16)
        layout = QVBoxLayout()
        layout.setContentsMargins(16, 16, 16, 16)
        # Tight top spacing so the left editor sits higher,
        # leaving the freed height to the keyframe list box.
        layout.setSpacing(8)
        self._editor_column = QWidget(self)
        self._editor_column.setObjectName("panel")
        self._editor_column.setProperty("variant", "peach")
        self._editor_column.setLayout(layout)
        title = QLabel("Keyframe editor")
        title.setObjectName("section")
        layout.addWidget(title)
        hint = QLabel("Framing moves between keyframes. "
                      "Ctrl+click the timeline to add one, "
                      "drag a dot to move it.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.summary_label = QLabel("")
        self.summary_label.setObjectName("muted")
        self.summary_label.setAccessibleName("Keyframe summary")
        layout.addWidget(self.summary_label)
        self._canvas = _TimelineCanvas(self)
        self._canvas.pressed.connect(self._on_pressed)
        self._canvas.dragged.connect(self._on_dragged)
        self._canvas.released.connect(self._on_released)
        layout.addWidget(self._canvas)

        # List of keyframes with full details.
        self.keyframe_list = QListWidget()
        self.keyframe_list.setAccessibleName("Keyframe list")
        self.keyframe_list.setAccessibleDescription(
            "Select a keyframe to edit its time, X, Y, zoom, "
            "easing mode and hold duration.")
        self.keyframe_list.setMinimumHeight(124)
        self.keyframe_list.setMaximumHeight(160)
        self.keyframe_list.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.keyframe_list.setUniformItemSizes(True)
        self.keyframe_list.setAlternatingRowColors(False)
        self.keyframe_list.setStyleSheet(
            "QListWidget { background: rgba(255, 255, 255, 0.88);"
            " color: #4A2C6D;"
            " border: 3px solid #E6E6FA; border-radius: 18px;"
            " padding: 8px; outline: none; }"
            "QListWidget::item { padding: 8px;"
            " border-radius: 12px; }"
            "QListWidget::item:selected { background: #F7DCE8;"
            " color: #4A2C6D; }")
        self.keyframe_list.currentRowChanged.connect(
            self._on_list_row)
        layout.addWidget(self.keyframe_list, 1)

        # Detail / customization controls for the selected (or
        # next) keyframe.
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(8)
        for col in range(3):
            grid.setColumnStretch(col, 1)
        self.time_spin = _spin(0, self._max_time, 0, "s",
                               "Keyframe time in seconds",
                               step=0.1, decimals=1)
        self.x_spin = _spin(-100, 100, 0, "%",
                            "Keyframe X shift percent")
        self.y_spin = _spin(-100, 100, 0, "%",
                            "Keyframe Y shift percent")
        self.zoom_spin = _spin(100, 300, 100, "%",
                               "Keyframe zoom percent")
        self.hold_spin = _spin(0, 30, 0, "s",
                               "Keyframe hold duration in seconds",
                               step=0.1, decimals=1)
        self.mode_combo = QComboBox()
        self.mode_combo.setMinimumHeight(36)
        self.mode_combo.setAccessibleName("Keyframe easing mode")
        for mode in EASING_MODES:
            self.mode_combo.addItem(EASING_LABELS[mode], mode)
        self.mode_combo.setCurrentIndex(
            self.mode_combo.findData(self.default_easing))
        fields = [("Time", self.time_spin), ("X shift", self.x_spin),
                  ("Y shift", self.y_spin), ("Zoom", self.zoom_spin),
                  ("Mode", self.mode_combo), ("Hold", self.hold_spin)]
        for i, (label, control) in enumerate(fields):
            row, col = divmod(i, 3)
            cell = QVBoxLayout()
            cell.setSpacing(8)
            caption = QLabel(label)
            caption.setObjectName("muted")
            cell.addWidget(caption)
            cell.addWidget(control)
            grid.addLayout(cell, row, col)
        layout.addLayout(grid)
        for spin in (self.time_spin, self.x_spin, self.y_spin,
                     self.zoom_spin, self.hold_spin):
            spin.valueChanged.connect(self._on_detail_edited)
        self.mode_combo.currentIndexChanged.connect(
            self._on_detail_edited)

        # Preview time state. The live-preview transport row
        # (play / scrubber / time) is the only visible control;
        # the spin/label stay as the synced state + accessible
        # values, not as a duplicate row in the editor.
        self.preview_time_spin = _spin(
            0, self._max_time, 0, "s",
            "Preview time in seconds", step=0.1, decimals=2)
        self.preview_time_spin.setParent(self)
        self.preview_time_spin.hide()
        self.preview_time_spin.valueChanged.connect(
            lambda _v: self._refresh_preview())
        self.preview_label = QLabel("", self)
        self.preview_label.setAccessibleName(
            "Interpolated framing preview values")
        self.preview_label.hide()

        # Grouped action rows: equal-unit grid columns, 8px
        # gaps. (The old row set every button's minimum width
        # to the widest label, so the editor's minimum width
        # ballooned to ~1434px: narrow stacking never triggered
        # and the right side clipped inside the window.)
        # Long labels (Apply, Snap) span two units instead.
        # _layout_button_rows() reflows to fewer columns when
        # the editor stacks narrow, so nothing squeezes.
        def action_grid():
            grid = QGridLayout()
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setHorizontalSpacing(8)
            grid.setVerticalSpacing(8)
            return grid

        self._main_grid = action_grid()
        self._tools_grid = action_grid()
        self._preset_grid = action_grid()
        self._stacked = None

        self.add_button = self._button(
            "+ Add", "Add keyframe from detail controls",
            self._on_add_keyframe)
        self.duplicate_button = self._button(
            "Duplicate", "Duplicate selected keyframe",
            self.duplicate_selected)
        self.delete_button = self._button(
            "Delete", "Delete selected keyframe",
            self.delete_selected)
        self.reset_button = self._button(
            "Reset", "Remove all keyframes", self.clear_all)
        self.apply_button = self._button(
            "Apply to re-render",
            "Apply keyframes and re-render the clip",
            self.apply_requested.emit)
        self.apply_button.setObjectName("primary")
        # Explicit primary styling on the button itself: relying
        # only on the app theme's QPushButton#primary rule left it
        # washed-out white-on-cream when the theme was applied
        # after construction (objectName change not repolished).
        self.apply_button.setCursor(
            Qt.CursorShape.PointingHandCursor)
        self.apply_button.setStyleSheet(
            "QPushButton { background: #C22E63; color: #FFFFFF;"
            " border: 3px solid #FFFFFF; border-radius: 18px;"
            " padding: 8px 16px; font-weight: 800; }"
            "QPushButton:hover { background: #A82655;"
            " color: #FFFFFF; border-color: #FFFFFF; }"
            "QPushButton:pressed { background: #8F1F49;"
            " color: #FFFFFF; border-color: #FFFFFF; }"
            "QPushButton:focus { border: 3px solid #4A2C6D; }"
            "QPushButton:disabled { background: #F3D9E4;"
            " color: #8A5A72; border-color: #FFFFFF; }")
        # Legacy aliases used by older code/tests.
        self._btn_add = self.add_button
        self._btn_remove = self.delete_button
        self._btn_reset = self.reset_button
        # Row 1: main actions, Apply spans two units at the end
        # (full-width second row when stacked narrow).
        layout.addLayout(self._main_grid)

        # Row 2: edit tools in three groups -- history,
        # clipboard, playhead -- all the same height/width.
        self.undo_button = self._tool_button(
            "Undo", "Undo last keyframe edit (Ctrl+Z)", self.undo)
        self.redo_button = self._tool_button(
            "Redo", "Redo keyframe edit (Ctrl+Y)", self.redo)
        self.copy_button = self._tool_button(
            "Copy", "Copy selected keyframe (Ctrl+C)",
            self.copy_selected)
        self.paste_button = self._tool_button(
            "Paste", "Paste keyframe at the playhead (Ctrl+V)",
            self.paste_keyframe)
        self.snap_button = self._tool_button(
            "Snap to playhead",
            "Move selected keyframe to the preview playhead time",
            self.snap_selected_to_playhead)
        self.nudge_back_button = self._tool_button(
            "\u25c0 0.1s", "Nudge selected keyframe 0.1s earlier",
            lambda: self.nudge_selected(-0.1))
        self.nudge_forward_button = self._tool_button(
            "0.1s \u25b6", "Nudge selected keyframe 0.1s later",
            lambda: self.nudge_selected(0.1))
        layout.addLayout(self._tools_grid)

        # Row 3: preset moves, label on its own line above six
        # equal buttons so nothing squeezes.
        preset_label = QLabel("Preset move (3s, at playhead)")
        preset_label.setObjectName("muted")
        layout.addWidget(preset_label)
        self.preset_buttons = {}
        preset_list = []
        for name, text in (("zoom-in", "Zoom in"),
                           ("zoom-out", "Zoom out"),
                           ("pan-left", "Pan left"),
                           ("pan-right", "Pan right"),
                           ("pan-up", "Pan up"),
                           ("pan-down", "Pan down")):
            button = self._tool_button(
                text, f"Add a {text.lower()} preset move at the playhead",
                lambda _checked=False, n=name: self.apply_preset(n))
            self.preset_buttons[name] = button
            preset_list.append(button)
        self._preset_list = preset_list
        layout.addLayout(self._preset_grid)
        # Top-pack the controls; extra height goes to the list
        # (capped) and then this stretch, not into row gaps.
        layout.addStretch(1)

        # Live preview beside the editor: clean Source/Output
        # panel with one tidy transport row under it --
        # Play, scrubber, current / total time.
        preview_panel = QVBoxLayout()
        preview_panel.setContentsMargins(16, 16, 16, 16)
        preview_panel.setSpacing(8)
        self._preview_column = QWidget(self)
        self._preview_column.setObjectName("panel")
        self._preview_column.setProperty("variant", "lilac")
        self._preview_column.setLayout(preview_panel)
        self.live_preview = _LivePreviewCanvas(self._preview_column)
        preview_panel.addWidget(self.live_preview, 1)
        # Transport: compact Play + time, so the scrubber gets
        # a long clean track across most of the panel width.
        play_row = QHBoxLayout()
        play_row.setContentsMargins(0, 0, 0, 0)
        play_row.setSpacing(8)
        self.preview_play_button = self._button(
            "Play", "Play the keyframe framing animation",
            self.toggle_preview_play)
        # Compact pill: theme button padding would clip "Play".
        self.preview_play_button.setStyleSheet(
            "QPushButton { padding: 4px 6px;"
            " background: rgba(255, 255, 255, 0.88);"
            " border: 3px solid #E6E6FA; border-radius: 16px;"
            " color: #4A2C6D; font-weight: 700; }"
            "QPushButton:hover { background: #FFFFFF;"
            " border-color: #FFFFFF; }")
        self.preview_play_button.setMinimumWidth(64)
        self.preview_play_button.setFixedWidth(64)
        self.preview_play_button.setMinimumHeight(32)
        play_row.addWidget(self.preview_play_button)
        self.preview_scrub = QSlider(Qt.Orientation.Horizontal)
        self.preview_scrub.setObjectName("previewScrub")
        self.preview_scrub.setAccessibleName("Preview time scrubber")
        self.preview_scrub.setMinimumHeight(32)
        self.preview_scrub.setCursor(
            Qt.CursorShape.PointingHandCursor)
        self.preview_scrub.setRange(0, int(self._max_time * 10))
        self.preview_scrub.setPageStep(10)  # 1 second
        # Clean track: elapsed part pink, rest soft lilac-white,
        # small white-ringed handle -- no ticks, no border box.
        self.preview_scrub.setStyleSheet(
            "QSlider#previewScrub { background: transparent; }"
            "QSlider#previewScrub::groove:horizontal {"
            " height: 6px; border: none; border-radius: 3px;"
            " background: #E3D9F2; }"
            "QSlider#previewScrub::sub-page:horizontal {"
            " height: 6px; border: none; border-radius: 3px;"
            " background: #C22E63; }"
            "QSlider#previewScrub::add-page:horizontal {"
            " height: 6px; border: none; border-radius: 3px;"
            " background: #E3D9F2; }"
            "QSlider#previewScrub::handle:horizontal {"
            " width: 18px; height: 18px; margin: -6px 0;"
            " border-radius: 9px; background: #C22E63;"
            " border: none; }"
            "QSlider#previewScrub::handle:horizontal:hover {"
            " background: #A82556; }")
        self.preview_scrub.valueChanged.connect(
            lambda v: self.preview_time_spin.setValue(v / 10.0))
        play_row.addWidget(self.preview_scrub, 1)
        self.preview_time_label = QLabel("0.0 / 0.0s")
        self.preview_time_label.setObjectName("muted")
        self.preview_time_label.setAccessibleName("Preview time")
        self.preview_time_label.setAlignment(
            Qt.AlignmentFlag.AlignRight
            | Qt.AlignmentFlag.AlignVCenter)
        self.preview_time_label.setFixedWidth(64)
        play_row.addWidget(self.preview_time_label)
        preview_panel.addLayout(play_row)
        self.live_preview.setMinimumSize(280, 320)
        self.live_preview.setSizePolicy(QSizePolicy.Policy.Expanding,
                                        QSizePolicy.Policy.Expanding)
        self.preview_scrub.setMinimumWidth(120)
        self._content_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._content_layout.setContentsMargins(0, 0, 0, 0)
        self._content_layout.setSpacing(16)
        self._content_layout.addWidget(self._editor_column, 3)
        self._content_layout.addWidget(self._preview_column, 2)
        outer.addLayout(self._content_layout, 1)
        self._update_content_direction()
        self._preview_timer = QTimer(self)
        self._preview_timer.setInterval(50)
        self._preview_timer.timeout.connect(
            lambda: self._advance_preview(0.05))
        if keyframes:
            self.set_keyframes(keyframes)
        else:
            self._refresh()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt naming
        super().resizeEvent(event)
        self._update_content_direction()

    def _update_content_direction(self) -> None:
        """Stack preview and controls when the wizard page is narrow."""
        if not hasattr(self, "_content_layout"):
            return
        stacked = self.width() < 900
        direction = (QBoxLayout.Direction.TopToBottom if stacked
                     else QBoxLayout.Direction.LeftToRight)
        if self._content_layout.direction() != direction:
            self._content_layout.setDirection(direction)
        if self._stacked != stacked:
            self._stacked = stacked
            self._layout_button_rows(stacked)

    def _layout_button_rows(self, stacked: bool) -> None:
        """Place action buttons on equal-unit grids.

        Wide: one row per group, Apply/Snap span two units.
        Stacked narrow: fewer columns, extra rows, so labels
        never squeeze or clip at small window widths.
        """
        main = [self.add_button, self.duplicate_button,
                self.delete_button, self.reset_button]
        tools = [self.undo_button, self.redo_button,
                 self.copy_button, self.paste_button]
        nudges = [self.nudge_back_button,
                  self.nudge_forward_button]
        if stacked:
            specs = [
                (self._main_grid, 4,
                 [(b, 0, i, 1) for i, b in enumerate(main)]
                 + [(self.apply_button, 1, 0, 4)]),
                (self._tools_grid, 4,
                 [(b, 0, i, 1) for i, b in enumerate(tools)]
                 + [(self.snap_button, 1, 0, 2)]
                 + [(b, 1, 2 + i, 1)
                    for i, b in enumerate(nudges)]),
                (self._preset_grid, 3,
                 [(b, i // 3, i % 3, 1)
                  for i, b in enumerate(self._preset_list)]),
            ]
        else:
            specs = [
                (self._main_grid, 6,
                 [(b, 0, i, 1) for i, b in enumerate(main)]
                 + [(self.apply_button, 0, 4, 2)]),
                (self._tools_grid, 8,
                 [(b, 0, i, 1) for i, b in enumerate(tools)]
                 + [(self.snap_button, 0, 4, 2)]
                 + [(b, 0, 6 + i, 1)
                    for i, b in enumerate(nudges)]),
                (self._preset_grid, 6,
                 [(b, 0, i, 1)
                  for i, b in enumerate(self._preset_list)]),
            ]
        for grid, columns, placements in specs:
            for button, _row, _col, _span in placements:
                grid.removeWidget(button)
                button.setMinimumWidth(0)
                button.setFixedHeight(44)
                # Ignored horizontally: Expanding still honours
                # each label's minimumSizeHint, so on wider
                # Windows fonts one column (Paste, 87px) stretched
                # past the equal unit (74px) and broke the grid.
                button.setSizePolicy(
                    QSizePolicy.Policy.Ignored,
                    QSizePolicy.Policy.Fixed)
            for col in range(8):
                grid.setColumnStretch(
                    col, 1 if col < columns else 0)
            for button, row, col, span in placements:
                grid.addWidget(button, row, col, 1, span)

    def _button(self, text, accessible, slot):
        button = QPushButton(text)
        button.setObjectName("secondary")
        button.setMinimumHeight(44)
        button.setMinimumWidth(0)
        button.setAccessibleName(accessible)
        button.setToolTip(accessible)
        button.clicked.connect(slot)
        return button

    def _tool_button(self, text, accessible, slot):
        button = self._button(text, accessible, slot)
        button.setMinimumWidth(0)
        button.setFixedHeight(44)
        return button

    # ------------------------------------------------------------ state

    @property
    def max_time(self) -> float:
        return self._max_time

    @property
    def selected_index(self) -> int | None:
        return self._selected_index

    def set_max_time(self, max_time: float) -> None:
        self._max_time = max(float(max_time), self._min_time + 1.0)
        self.time_spin.setMaximum(self._max_time)
        self.preview_time_spin.setMaximum(self._max_time)
        if hasattr(self, "preview_scrub"):
            self.preview_scrub.setMaximum(int(self._max_time * 10))
        self._refresh()

    def get_keyframes(self) -> List[KeyframePoint]:
        return [KeyframePoint(k.time, k.offset, k.zoom, y=k.y,
                              easing=k.easing, hold=k.hold)
                for k in self._keyframes]

    def set_keyframes(self, kfs: List[KeyframePoint]) -> None:
        incoming = sorted((k.as_tuple() for k in kfs),
                          key=lambda t: t[0])
        current = sorted((k.as_tuple() for k in self._keyframes),
                         key=lambda t: t[0])
        if incoming != current:
            # A genuinely different set (e.g. another clip):
            # old undo history no longer applies. The main
            # window syncing our own edit back keeps history.
            self._undo_stack.clear()
            self._redo_stack.clear()
        selected_time = None
        if self._selected_index is not None and \
                self._selected_index < len(self._keyframes):
            selected_time = self._keyframes[self._selected_index].time
        self._keyframes = sorted(
            (KeyframePoint(self._clamp_time(k.time), k.offset,
                           k.zoom, y=k.y, easing=k.easing,
                           hold=k.hold) for k in kfs),
            key=lambda k: k.time)
        self._selected_index = None
        if selected_time is not None:
            for i, kf in enumerate(self._keyframes):
                if abs(kf.time - selected_time) < 0.05:
                    self._selected_index = i
                    break
        self._refresh()

    def _clamp_time(self, t: float) -> float:
        return max(self._min_time, min(self._max_time, float(t)))

    def select_keyframe(self, index: int | None) -> None:
        if index is not None and not (0 <= index < len(self._keyframes)):
            index = None
        self._selected_index = index
        if index is not None:
            self.preview_time_spin.setValue(
                self._keyframes[index].time)
        self._refresh()
        self.selection_changed.emit(
            self._keyframes[index] if index is not None else None)

    def _detail_point(self) -> KeyframePoint:
        return KeyframePoint(
            self._clamp_time(self.time_spin.value()),
            self.x_spin.value() / 100.0,
            self.zoom_spin.value() / 100.0,
            y=self.y_spin.value() / 100.0,
            easing=self.mode_combo.currentData(),
            hold=self.hold_spin.value())

    def _refresh(self) -> None:
        self._syncing = True
        try:
            self._canvas.keyframes = self._keyframes
            self._canvas.selected_index = self._selected_index
            self._canvas.min_time = self._min_time
            self._canvas.max_time = self._max_time
            self._canvas.update()
            self.keyframe_list.clear()
            for i, kf in enumerate(self._keyframes):
                row = kf.describe(i)
                speed = self.segment_speed(i)
                if speed is not None:
                    row += f"  Speed {speed:.0%}/s"
                self.keyframe_list.addItem(row)
            self.summary_label.setText(self.summary_text())
            if self._selected_index is not None:
                self.keyframe_list.setCurrentRow(self._selected_index)
                kf = self._keyframes[self._selected_index]
                self.time_spin.setValue(kf.time)
                self.x_spin.setValue(round(kf.offset * 100))
                self.y_spin.setValue(round(kf.y * 100))
                self.zoom_spin.setValue(round(kf.zoom * 100))
                self.hold_spin.setValue(kf.hold)
                self.mode_combo.setCurrentIndex(
                    self.mode_combo.findData(kf.easing))
            has_selection = self._selected_index is not None
            self.duplicate_button.setEnabled(has_selection)
            self.delete_button.setEnabled(has_selection)
            self.reset_button.setEnabled(bool(self._keyframes))
            self.copy_button.setEnabled(has_selection)
            self.snap_button.setEnabled(has_selection)
            self.nudge_back_button.setEnabled(has_selection)
            self.nudge_forward_button.setEnabled(has_selection)
            self.paste_button.setEnabled(self._copied is not None)
            self.undo_button.setEnabled(bool(self._undo_stack))
            self.redo_button.setEnabled(bool(self._redo_stack))
        finally:
            self._syncing = False
        self._refresh_preview()

    def _refresh_preview(self) -> None:
        t = self.preview_time_spin.value()
        x, y, zoom = interpolate_framing(
            [k.as_tuple() for k in self._keyframes], t,
            self.default_offset, self.default_zoom, self.default_y)
        self.preview_label.setText(
            f"At {t:.1f}s: X {x:+.0%}  Y {y:+.0%}  Zoom {zoom:.0%}")
        if hasattr(self, "live_preview"):
            self.live_preview.set_framing(x, y, zoom, t)
            self.preview_scrub.blockSignals(True)
            self.preview_scrub.setValue(int(round(t * 10)))
            self.preview_scrub.blockSignals(False)
            self.preview_time_label.setText(
                f"{t:.1f} / {self._max_time:.1f}s")

    def set_preview_frame(self, image) -> None:
        """Show this clip frame in the live preview panel."""
        self.live_preview.set_frame(image)

    def set_preview_aspect(self, aspect: float) -> None:
        """Crop aspect (width/height) drawn in the preview."""
        self.live_preview.aspect = max(0.05, float(aspect))
        self.live_preview.update()

    def toggle_preview_play(self) -> None:
        if self._preview_timer.isActive():
            self._preview_timer.stop()
            self.preview_play_button.setText("Play")
            return
        if self.preview_time_spin.value() >= self._max_time:
            self.preview_time_spin.setValue(self._min_time)
        self._preview_timer.start()
        self.preview_play_button.setText("Pause")

    def _advance_preview(self, dt: float) -> None:
        t = self.preview_time_spin.value() + dt
        if t >= self._max_time:
            self.preview_time_spin.setValue(self._max_time)
            self._preview_timer.stop()
            self.preview_play_button.setText("Play")
        else:
            self.preview_time_spin.setValue(t)

    def _emit_all(self) -> None:
        self.keyframes_changed.emit(self.get_keyframes())

    # ------------------------------------------------------------ edits

    def add_keyframe(self, point: KeyframePoint) -> None:
        self._push_history()
        point = KeyframePoint(self._clamp_time(point.time),
                              point.offset, point.zoom, y=point.y,
                              easing=point.easing, hold=point.hold)
        for i, kf in enumerate(self._keyframes):
            if abs(kf.time - point.time) < 0.5:
                self._keyframes[i] = point
                self._selected_index = i
                self._refresh()
                self.keyframe_changed.emit(point)
                self._emit_all()
                return
        self._keyframes.append(point)
        self._keyframes.sort(key=lambda k: k.time)
        self._selected_index = self._keyframes.index(point)
        self._refresh()
        self.keyframe_added.emit(point)
        self._emit_all()

    def remove_keyframe(self, time: float) -> None:
        for i, kf in enumerate(self._keyframes):
            if abs(kf.time - time) < 0.5:
                self._push_history()
                removed = self._keyframes.pop(i)
                self._selected_index = None
                self._refresh()
                self.keyframe_removed.emit(removed.time)
                self._emit_all()
                return

    def delete_selected(self) -> None:
        if self._selected_index is not None and \
                0 <= self._selected_index < len(self._keyframes):
            self.remove_keyframe(
                self._keyframes[self._selected_index].time)

    # Legacy name.
    _on_remove_keyframe = delete_selected

    def duplicate_selected(self) -> None:
        if self._selected_index is None or \
                not (0 <= self._selected_index < len(self._keyframes)):
            return
        source = self._keyframes[self._selected_index]
        later = [k.time for k in self._keyframes
                 if k.time > source.time + 0.5]
        if later:
            new_time = (source.time + later[0]) / 2.0
        else:
            new_time = min(self._max_time, source.time + 2.0)
        if abs(new_time - source.time) < 0.5:
            new_time = max(self._min_time, source.time - 2.0)
        self.add_keyframe(KeyframePoint(
            new_time, source.offset, source.zoom, y=source.y,
            easing=source.easing, hold=source.hold))

    def clear_all(self) -> None:
        if not self._keyframes:
            return
        self._push_history()
        self._keyframes = []
        self._selected_index = None
        self._refresh()
        self.keyframe_removed.emit(0.0)
        self._emit_all()

    def _on_detail_edited(self, _value=None) -> None:
        if self._syncing or self._selected_index is None:
            return
        # Coalesce a burst of spin/combo changes into one undo.
        now = _time.monotonic()
        if now - self._last_detail_push > 0.8:
            self._push_history()
            self._last_detail_push = now
        point = self._detail_point()
        self._keyframes[self._selected_index] = point
        self._keyframes.sort(key=lambda k: k.time)
        self._selected_index = self._keyframes.index(point)
        self._refresh()
        self.keyframe_changed.emit(point)
        self._emit_all()

    def _on_list_row(self, row: int) -> None:
        if self._syncing or row < 0:
            return
        self.select_keyframe(row)

    # ------------------------------------------------------------ details

    def summary_text(self) -> str:
        """One-line stats: count, span, zoom and X ranges."""
        if not self._keyframes:
            return "No keyframes yet."
        kfs = self._keyframes
        noun = "keyframe" if len(kfs) == 1 else "keyframes"
        zooms = [k.zoom for k in kfs]
        xs = [k.offset for k in kfs]
        return (f"{len(kfs)} {noun} \u00b7 "
                f"{kfs[0].time:.1f}\u2013{kfs[-1].time:.1f}s \u00b7 "
                f"Zoom {min(zooms):.0%}\u2013{max(zooms):.0%} \u00b7 "
                f"X {min(xs):+.0%} to {max(xs):+.0%}")

    def segment_speed(self, index: int) -> float | None:
        """Framing speed of the move into keyframe ``index``.

        Combined X/Y/zoom change per moving second (the source
        keyframe's hold does not count); None for the first.
        """
        if index <= 0 or index >= len(self._keyframes):
            return None
        src, dst = self._keyframes[index - 1], self._keyframes[index]
        move = max(0.1, dst.time - src.time - src.hold)
        distance = math.sqrt((dst.offset - src.offset) ** 2
                             + (dst.y - src.y) ** 2
                             + (dst.zoom - src.zoom) ** 2)
        return distance / move

    # ------------------------------------------------------------ history

    def _snapshot(self):
        return ([k.to_dict() for k in self._keyframes],
                self._selected_index)

    def _push_history(self) -> None:
        self._undo_stack.append(self._snapshot())
        if len(self._undo_stack) > 100:
            self._undo_stack.pop(0)
        self._redo_stack.clear()

    def _restore(self, snapshot) -> None:
        rows, selected = snapshot
        self._keyframes = [KeyframePoint.from_dict(r) for r in rows]
        self._selected_index = selected if (
            selected is not None
            and selected < len(self._keyframes)) else None
        self._refresh()
        self._emit_all()

    def undo(self) -> bool:
        if not self._undo_stack:
            return False
        self._redo_stack.append(self._snapshot())
        self._restore(self._undo_stack.pop())
        return True

    def redo(self) -> bool:
        if not self._redo_stack:
            return False
        self._undo_stack.append(self._snapshot())
        self._restore(self._redo_stack.pop())
        return True

    # ------------------------------------------------------------ clipboard

    def copy_selected(self) -> bool:
        if self._selected_index is None or not (
                0 <= self._selected_index < len(self._keyframes)):
            return False
        kf = self._keyframes[self._selected_index]
        self._copied = KeyframePoint(
            kf.time, kf.offset, kf.zoom, y=kf.y,
            easing=kf.easing, hold=kf.hold)
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(json.dumps(
                {"cut2clip_keyframe": self._copied.to_dict()}))
        self._refresh()
        return True

    def paste_keyframe(self) -> bool:
        point = self._copied
        if point is None:
            clipboard = QGuiApplication.clipboard()
            text = clipboard.text() if clipboard is not None else ""
            try:
                data = json.loads(text)["cut2clip_keyframe"]
                point = KeyframePoint.from_dict(data)
            except (ValueError, KeyError, TypeError):
                return False
        self.add_keyframe(KeyframePoint(
            self.preview_time_spin.value(), point.offset,
            point.zoom, y=point.y, easing=point.easing,
            hold=point.hold))
        return True

    # ------------------------------------------------------------ move tools

    def _move_selected_to(self, new_time: float) -> None:
        if self._selected_index is None or not (
                0 <= self._selected_index < len(self._keyframes)):
            return
        self._push_history()
        kf = self._keyframes[self._selected_index]
        moved = KeyframePoint(
            self._clamp_time(new_time), kf.offset, kf.zoom,
            y=kf.y, easing=kf.easing, hold=kf.hold)
        self._keyframes[self._selected_index] = moved
        self._keyframes.sort(key=lambda k: k.time)
        self._selected_index = self._keyframes.index(moved)
        self._refresh()
        self.keyframe_changed.emit(moved)
        self._emit_all()

    def snap_selected_to_playhead(self) -> None:
        self._move_selected_to(self.preview_time_spin.value())

    def nudge_selected(self, delta: float) -> None:
        if self._selected_index is None or not (
                0 <= self._selected_index < len(self._keyframes)):
            return
        self._move_selected_to(
            self._keyframes[self._selected_index].time + delta)

    def apply_preset(self, name: str) -> None:
        """Add a ready-made 3s move starting at the playhead."""
        start_x, start_y, start_zoom = interpolate_framing(
            [k.as_tuple() for k in self._keyframes],
            self.preview_time_spin.value(),
            self.default_offset, self.default_zoom, self.default_y)
        end_x, end_y, end_zoom = start_x, start_y, start_zoom
        if name == "zoom-in":
            end_zoom = start_zoom * 1.5
        elif name == "zoom-out":
            start_zoom = max(start_zoom, 1.5)
            end_zoom = 1.0
        elif name == "pan-left":
            end_x = start_x - 0.5
        elif name == "pan-right":
            end_x = start_x + 0.5
        elif name == "pan-up":
            end_y = start_y - 0.5
        elif name == "pan-down":
            end_y = start_y + 0.5
        else:
            return
        t0 = self.preview_time_spin.value()
        t1 = min(self._max_time, t0 + 3.0)
        if t1 - t0 < 0.5:  # playhead at the end: move backwards
            t0 = max(self._min_time, t1 - 3.0)
        self._push_history()
        for point in (
                KeyframePoint(t0, start_x, start_zoom, y=start_y,
                              easing="smooth"),
                KeyframePoint(t1, end_x, end_zoom, y=end_y,
                              easing="smooth")):
            self._keyframes = [
                k for k in self._keyframes
                if abs(k.time - point.time) >= 0.5]
            self._keyframes.append(point)
        self._keyframes.sort(key=lambda k: k.time)
        self._selected_index = len(self._keyframes) - 1
        self._refresh()
        self._emit_all()

    # ------------------------------------------------------------ mouse/keys

    def _nearest_index(self, time: float) -> int | None:
        best, best_dist = None, 0.5
        for i, kf in enumerate(self._keyframes):
            dist = abs(kf.time - time)
            if dist < best_dist:
                best, best_dist = i, dist
        return best

    def _on_pressed(self, time: float, ctrl: bool) -> None:
        self.setFocus()
        index = self._nearest_index(time)
        if index is not None:
            self._selected_index = index
            self._dragging = True
            self._push_history()  # one undo for the whole drag
        elif ctrl:
            self.add_keyframe(KeyframePoint(
                time, self.default_offset, self.default_zoom,
                y=self.default_y, easing=self.default_easing,
                hold=self.default_hold))
            self._dragging = True
        else:
            self._selected_index = None
        self._refresh()
        self.selection_changed.emit(
            self._keyframes[self._selected_index]
            if self._selected_index is not None else None)

    def _on_dragged(self, time: float) -> None:
        if not self._dragging or self._selected_index is None:
            return
        kf = self._keyframes[self._selected_index]
        moved = KeyframePoint(self._clamp_time(time), kf.offset,
                              kf.zoom, y=kf.y, easing=kf.easing,
                              hold=kf.hold)
        self._keyframes[self._selected_index] = moved
        self._keyframes.sort(key=lambda k: k.time)
        self._selected_index = self._keyframes.index(moved)
        self._refresh()
        self.keyframe_changed.emit(moved)
        self._emit_all()

    def _on_released(self) -> None:
        # Selection survives release so Delete can act on it.
        self._dragging = False

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_selected()
            event.accept()
            return
        if event.key() == Qt.Key.Key_D and \
                event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.duplicate_selected()
            event.accept()
            return
        ctrl = bool(event.modifiers()
                    & Qt.KeyboardModifier.ControlModifier)
        if ctrl and event.key() == Qt.Key.Key_Z:
            self.undo()
            event.accept()
            return
        if ctrl and event.key() in (Qt.Key.Key_Y,):
            self.redo()
            event.accept()
            return
        if ctrl and event.key() == Qt.Key.Key_C:
            self.copy_selected()
            event.accept()
            return
        if ctrl and event.key() == Qt.Key.Key_V:
            self.paste_keyframe()
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            step = 1.0 if event.modifiers() & \
                Qt.KeyboardModifier.ShiftModifier else 0.1
            self.nudge_selected(
                -step if event.key() == Qt.Key.Key_Left else step)
            event.accept()
            return
        super().keyPressEvent(event)

    # ------------------------------------------------------------ buttons

    def _on_add_keyframe(self) -> None:
        # Detail controls hold the values; if they still show the
        # untouched defaults at t=0, add at the playhead defaults
        # the main window supplied instead of stacking at zero.
        point = self._detail_point()
        if not self._keyframes and point.time == 0.0 and \
                self._selected_index is None:
            point = KeyframePoint(
                (self._min_time + self._max_time) / 2.0,
                self.default_offset, self.default_zoom,
                y=self.default_y, easing=self.default_easing,
                hold=self.default_hold)
        self.add_keyframe(point)


class KeyframePresetManager:
    """Saved keyframe sets as JSON under ``<config>/keyframes/``."""

    @staticmethod
    def _folder():
        return config_dir() / "keyframes"

    @staticmethod
    def _path(name: str):
        if not _valid_name(name):
            return None
        return KeyframePresetManager._folder() / f"{name.strip()}.json"

    @staticmethod
    def list_presets() -> list[dict]:
        folder = KeyframePresetManager._folder()
        presets = []
        if folder.is_dir():
            for path in sorted(folder.glob("*.json")):
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, OSError):
                    continue
                presets.append({
                    "name": path.stem,
                    "title": data.get("name", path.stem),
                    "description": data.get("description", ""),
                })
        return presets

    @staticmethod
    def save_preset(name: str, keyframes: list[dict],
                    description: str = "") -> bool:
        path = KeyframePresetManager._path(name)
        if path is None:
            return False
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(
                {"name": name.strip(), "description": description,
                 "keyframes": keyframes}, indent=2), encoding="utf-8")
            return True
        except OSError as exc:
            print(f"Warning: Could not save keyframe preset: {exc}",
                  file=sys.stderr)
            return False

    @staticmethod
    def load_preset(name: str) -> dict | None:
        path = KeyframePresetManager._path(name)
        if path is None or not path.is_file():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            print(f"Warning: Could not load keyframe preset: {exc}",
                  file=sys.stderr)
            return None
