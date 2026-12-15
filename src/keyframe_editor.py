"""Keyframe visual editor for Cut2Clip.

A timeline widget for the Review step's reframing keyframes:
click a marker to select it, drag to move it in time,
Ctrl+click to add one, Delete (or the Remove button) to drop it.
Keyframes are the same ``(time, offset, zoom)`` points
``src.keyframes`` interpolates; the main window syncs this widget
with its keyframe list in both directions.

Fixed from the 100-file zip version (2026-12-16): construction
crashed on a missing ``_refresh_display`` method, the paint event
drew the timeline over the whole widget including its buttons,
mouse coordinates were read against the wrong widget, releasing
the mouse cleared the selection so Remove could never work, and
the preset manager crashed listing presets (``str.is_dir``) with
a missing ``sys`` import.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass
from typing import List

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout, QWidget)

from .keyframes import clamp_offset, clamp_zoom
from .presets import _valid_name, config_dir


@dataclass
class KeyframePoint:
    time: float    # clip-relative seconds
    offset: float  # -1..1, fraction of crop width
    zoom: float    # >= 1

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "KeyframePoint":
        return cls(time=float(d.get("time", 0.0)),
                   offset=clamp_offset(d.get("offset", 0.0)),
                   zoom=clamp_zoom(d.get("zoom", 1.0)))

    def as_tuple(self) -> tuple[float, float, float]:
        return (round(float(self.time), 2), clamp_offset(self.offset),
                clamp_zoom(self.zoom))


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
        self.setMinimumHeight(64)
        self.setAccessibleName("Keyframe timeline")
        self.setAccessibleDescription(
            "Ctrl+click adds a keyframe, drag moves one, "
            "Delete removes the selected keyframe.")

    def time_from_x(self, x: float) -> float:
        if self.max_time <= self.min_time or self.width() <= 0:
            return self.min_time
        ratio = max(0.0, min(1.0, x / self.width()))
        return self.min_time + ratio * (self.max_time - self.min_time)

    def x_from_time(self, t: float) -> int:
        if self.max_time <= self.min_time:
            return 0
        ratio = (t - self.min_time) / (self.max_time - self.min_time)
        return max(0, min(self.width(), int(ratio * self.width())))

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
        painter.fillRect(self.rect(), QColor(255, 255, 255))
        painter.setFont(QFont("Arial", 7))
        span = max(1.0, self.max_time - self.min_time)
        tick = 5.0 if span <= 60 else 10.0
        t = self.min_time
        while t <= self.max_time + 0.001:
            x = self.x_from_time(t)
            painter.setPen(QColor(160, 140, 180))
            painter.drawLine(x, 0, x, 8)
            painter.setPen(QColor(107, 85, 133))
            painter.drawText(x - 15, 10, 30, 12,
                             Qt.AlignmentFlag.AlignCenter, f"{t:.0f}s")
            t += tick
        mid = h // 2 + 8
        painter.setPen(QPen(QColor(220, 205, 235), 2))
        painter.drawLine(0, mid, w, mid)
        if len(self.keyframes) > 1:
            painter.setPen(QPen(QColor(194, 46, 99), 2))
            points = [(self.x_from_time(k.time), mid)
                      for k in self.keyframes]
            for (x1, y1), (x2, y2) in zip(points, points[1:]):
                painter.drawLine(x1, y1, x2, y2)
        for i, kf in enumerate(self.keyframes):
            x = self.x_from_time(kf.time)
            selected = i == self.selected_index
            painter.setBrush(QColor(255, 150, 0) if selected
                             else QColor(194, 46, 99))
            painter.setPen(QPen(QColor(255, 255, 255), 2))
            painter.drawEllipse(x - 7, mid - 7, 14, 14)
            painter.setPen(QColor(74, 44, 109))
            painter.drawText(x - 20, mid + 10, 40, 12,
                             Qt.AlignmentFlag.AlignCenter, f"{kf.time:.1f}s")
        painter.end()
        super().paintEvent(event)


class TimelineWidget(QWidget):
    """Keyframe timeline with Add/Remove/Reset controls."""

    keyframe_changed = Signal(object)
    keyframe_added = Signal(object)
    keyframe_removed = Signal(float)
    keyframes_changed = Signal(list)  # list[KeyframePoint], any edit
    selection_changed = Signal(object)

    def __init__(self, keyframes: List[KeyframePoint] | None = None,
                 min_time: float = 0.0, max_time: float = 40.0,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self._keyframes: list[KeyframePoint] = []
        self._min_time = float(min_time)
        self._max_time = max(float(max_time), float(min_time) + 1.0)
        self._selected_index: int | None = None
        self._dragging = False
        # Values a Ctrl+click / Add keyframe is created with; the
        # main window keeps these at the Shift/Zoom slider values.
        self.default_offset = 0.0
        self.default_zoom = 1.0
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Keyframe editor")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(QLabel("Keyframe timeline "
                                "(Ctrl+click to add, drag to move):"))
        self._canvas = _TimelineCanvas(self)
        self._canvas.pressed.connect(self._on_pressed)
        self._canvas.dragged.connect(self._on_dragged)
        self._canvas.released.connect(self._on_released)
        layout.addWidget(self._canvas)
        buttons = QHBoxLayout()
        self._btn_add = QPushButton("+ Add")
        self._btn_add.setObjectName("secondary")
        self._btn_add.setAccessibleName("Add keyframe at midpoint")
        self._btn_remove = QPushButton("- Remove")
        self._btn_remove.setObjectName("secondary")
        self._btn_remove.setAccessibleName("Remove selected keyframe")
        self._btn_reset = QPushButton("Reset All")
        self._btn_reset.setObjectName("secondary")
        self._btn_reset.setAccessibleName("Remove all keyframes")
        self._btn_add.clicked.connect(self._on_add_keyframe)
        self._btn_remove.clicked.connect(self._on_remove_keyframe)
        self._btn_reset.clicked.connect(self.clear_all)
        buttons.addStretch()
        buttons.addWidget(self._btn_add)
        buttons.addWidget(self._btn_remove)
        buttons.addWidget(self._btn_reset)
        buttons.addStretch()
        layout.addLayout(buttons)
        if keyframes:
            self.set_keyframes(keyframes)
        else:
            self._refresh()

    # ------------------------------------------------------------ state

    @property
    def max_time(self) -> float:
        return self._max_time

    def set_max_time(self, max_time: float) -> None:
        self._max_time = max(float(max_time), self._min_time + 1.0)
        self._refresh()

    def get_keyframes(self) -> List[KeyframePoint]:
        return [KeyframePoint(k.time, k.offset, k.zoom)
                for k in self._keyframes]

    def set_keyframes(self, kfs: List[KeyframePoint]) -> None:
        self._keyframes = sorted(
            (KeyframePoint(self._clamp_time(k.time),
                           clamp_offset(k.offset), clamp_zoom(k.zoom))
             for k in kfs),
            key=lambda k: k.time)
        self._selected_index = None
        self._refresh()

    def _clamp_time(self, t: float) -> float:
        return max(self._min_time, min(self._max_time, float(t)))

    def _refresh(self) -> None:
        self._canvas.keyframes = self._keyframes
        self._canvas.selected_index = self._selected_index
        self._canvas.min_time = self._min_time
        self._canvas.max_time = self._max_time
        self._canvas.update()

    def _emit_all(self) -> None:
        self.keyframes_changed.emit(self.get_keyframes())

    # ------------------------------------------------------------ edits

    def add_keyframe(self, point: KeyframePoint) -> None:
        point = KeyframePoint(self._clamp_time(point.time),
                              clamp_offset(point.offset),
                              clamp_zoom(point.zoom))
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
                removed = self._keyframes.pop(i)
                self._selected_index = None
                self._refresh()
                self.keyframe_removed.emit(removed.time)
                self._emit_all()
                return

    def clear_all(self) -> None:
        if not self._keyframes:
            return
        self._keyframes = []
        self._selected_index = None
        self._refresh()
        self.keyframe_removed.emit(0.0)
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
        elif ctrl:
            self.add_keyframe(KeyframePoint(
                time, self.default_offset, self.default_zoom))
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
        moved = KeyframePoint(self._clamp_time(time), kf.offset, kf.zoom)
        self._keyframes[self._selected_index] = moved
        self._keyframes.sort(key=lambda k: k.time)
        self._selected_index = self._keyframes.index(moved)
        self._refresh()
        self.keyframe_changed.emit(moved)
        self._emit_all()

    def _on_released(self) -> None:
        # Selection survives release so Remove/Delete can act on it.
        self._dragging = False

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self._on_remove_keyframe()
            event.accept()
            return
        super().keyPressEvent(event)

    # ------------------------------------------------------------ buttons

    def _on_add_keyframe(self) -> None:
        mid = (self._min_time + self._max_time) / 2.0
        self.add_keyframe(KeyframePoint(
            mid, self.default_offset, self.default_zoom))

    def _on_remove_keyframe(self) -> None:
        if self._selected_index is not None and \
                0 <= self._selected_index < len(self._keyframes):
            self.remove_keyframe(
                self._keyframes[self._selected_index].time)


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
