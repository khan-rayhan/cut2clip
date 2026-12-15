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
import sys
from dataclasses import asdict, dataclass
from typing import List

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QGridLayout,
                               QHBoxLayout, QLabel, QListWidget,
                               QPushButton, QSpinBox, QVBoxLayout,
                               QWidget)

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
        self.setMinimumHeight(72)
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
        # Clay panel: cream fill, thick white border, soft radius.
        painter.setBrush(QColor(255, 247, 239))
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
        mid = h // 2 + 10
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


def _spin(minimum, maximum, value, suffix, name, step=1.0,
          decimals=0):
    spin = QDoubleSpinBox() if decimals else QSpinBox()
    spin.setRange(minimum, maximum)
    spin.setValue(value)
    spin.setSingleStep(step)
    if decimals:
        spin.setDecimals(decimals)
    spin.setSuffix(suffix)
    spin.setMinimumHeight(32)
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
        # Values a Ctrl+click / Add is created with; the main
        # window keeps X/Zoom at the Shift/Zoom slider values.
        self.default_offset = 0.0
        self.default_zoom = 1.0
        self.default_y = 0.0
        self.default_easing = "smooth"
        self.default_hold = 0.0
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Keyframe editor")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        title = QLabel("Keyframe editor — framing moves between "
                       "keyframes (Ctrl+click timeline to add, "
                       "drag to move):")
        title.setObjectName("option")
        title.setWordWrap(True)
        layout.addWidget(title)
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
        self.keyframe_list.setMinimumHeight(76)
        self.keyframe_list.setMaximumHeight(168)
        self.keyframe_list.currentRowChanged.connect(
            self._on_list_row)
        layout.addWidget(self.keyframe_list)

        # Detail / customization controls for the selected (or
        # next) keyframe.
        grid = QGridLayout()
        grid.setSpacing(6)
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
        self.mode_combo.setMinimumHeight(32)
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
            cell.setSpacing(2)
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

        # Interpolation preview at a chosen time.
        preview_row = QHBoxLayout()
        preview_row.setSpacing(8)
        preview_row.addWidget(QLabel("Preview at"))
        self.preview_time_spin = _spin(
            0, self._max_time, 0, "s",
            "Preview time in seconds", step=0.1, decimals=1)
        self.preview_time_spin.valueChanged.connect(
            lambda _v: self._refresh_preview())
        preview_row.addWidget(self.preview_time_spin)
        self.preview_label = QLabel("")
        self.preview_label.setObjectName("muted")
        self.preview_label.setAccessibleName(
            "Interpolated framing preview values")
        preview_row.addWidget(self.preview_label, 1)
        layout.addLayout(preview_row)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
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
        # Legacy aliases used by older code/tests.
        self._btn_add = self.add_button
        self._btn_remove = self.delete_button
        self._btn_reset = self.reset_button
        for button in (self.add_button, self.duplicate_button,
                       self.delete_button, self.reset_button):
            buttons.addWidget(button)
        buttons.addStretch()
        buttons.addWidget(self.apply_button)
        layout.addLayout(buttons)
        if keyframes:
            self.set_keyframes(keyframes)
        else:
            self._refresh()

    def _button(self, text, accessible, slot):
        button = QPushButton(text)
        button.setObjectName("secondary")
        button.setMinimumHeight(32)
        button.setAccessibleName(accessible)
        button.setToolTip(accessible)
        button.clicked.connect(slot)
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
        self._refresh()

    def get_keyframes(self) -> List[KeyframePoint]:
        return [KeyframePoint(k.time, k.offset, k.zoom, y=k.y,
                              easing=k.easing, hold=k.hold)
                for k in self._keyframes]

    def set_keyframes(self, kfs: List[KeyframePoint]) -> None:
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
                self.keyframe_list.addItem(kf.describe(i))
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

    def _emit_all(self) -> None:
        self.keyframes_changed.emit(self.get_keyframes())

    # ------------------------------------------------------------ edits

    def add_keyframe(self, point: KeyframePoint) -> None:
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
        self._keyframes = []
        self._selected_index = None
        self._refresh()
        self.keyframe_removed.emit(0.0)
        self._emit_all()

    def _on_detail_edited(self, _value=None) -> None:
        if self._syncing or self._selected_index is None:
            return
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
