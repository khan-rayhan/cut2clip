"""Keyframe editor UI tidy: grouped equal button rows, no overlap."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from src.keyframe_editor import KeyframePoint, TimelineWidget

_app = QApplication.instance() or QApplication([])


def _widget():
    w = TimelineWidget(
        [KeyframePoint(2.0, -0.3, 1.0),
         KeyframePoint(7.5, 0.25, 1.6, y=0.1, easing="smooth"),
         KeyframePoint(14.0, 0.0, 1.2)],
        min_time=0.0, max_time=20.0)
    w.resize(1080, 700)
    w.show()
    _app.processEvents()
    return w


def test_button_rows_equal_height_and_no_overlap():
    w = _widget()
    rows = [
        [w.add_button, w.duplicate_button, w.delete_button,
         w.reset_button, w.apply_button],
        [w.undo_button, w.redo_button, w.copy_button,
         w.paste_button, w.snap_button, w.nudge_back_button,
         w.nudge_forward_button],
        list(w.preset_buttons.values()),
    ]
    for row in rows:
        heights = {b.height() for b in row}
        assert len(heights) == 1, heights
        tops = {b.mapTo(w, b.rect().topLeft()).y() for b in row}
        assert len(tops) == 1, tops
        rects = sorted(
            (b.mapTo(w, b.rect().topLeft()).x(), b.width())
            for b in row)
        for (x1, w1), (x2, _w2) in zip(rects, rects[1:]):
            assert x1 + w1 <= x2  # no overlap, gap between


def test_tool_and_preset_buttons_equal_width():
    w = _widget()
    for row in ([w.undo_button, w.redo_button, w.copy_button,
                 w.paste_button],
                list(w.preset_buttons.values())):
        widths = [b.width() for b in row]
        assert max(widths) - min(widths) <= 2, widths


def test_everything_inside_widget_at_minimum_size():
    w = _widget()
    w.resize(w.minimumWidth(), w.minimumHeight())
    _app.processEvents()
    for b in [w.add_button, w.apply_button, w.snap_button,
              w.nudge_forward_button,
              *w.preset_buttons.values()]:
        pos = b.mapTo(w, b.rect().topLeft())
        assert pos.x() >= 0 and pos.y() >= 0
        assert pos.x() + b.width() <= w.width()
        assert pos.y() + b.height() <= w.height()
