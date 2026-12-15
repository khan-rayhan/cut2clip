"""Keyframe details: summary, speed, copy/paste, snap, nudge,
preset moves, undo/redo."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from src.keyframe_editor import KeyframePoint, TimelineWidget


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _widget():
    widget = TimelineWidget(max_time=40.0)
    widget.add_keyframe(KeyframePoint(
        5.0, 0.2, 1.2, y=-0.1, easing="smooth"))
    widget.add_keyframe(KeyframePoint(15.0, -0.3, 1.6))
    return widget


def test_summary_stats(app):
    widget = _widget()
    text = widget.summary_text()
    assert "2 keyframes" in text
    assert "5.0" in text and "15.0" in text
    assert "120" in text and "160" in text  # zoom range
    assert widget.summary_label.text() == text


def test_summary_empty(app):
    widget = TimelineWidget(max_time=40.0)
    assert "No keyframes" in widget.summary_text()


def test_per_keyframe_speed_in_list(app):
    widget = _widget()
    # Move into #2: dx .5, dy .1, dzoom .4 over 10s.
    speed = widget.segment_speed(1)
    assert speed == pytest.approx((0.5**2 + 0.1**2 + 0.4**2) ** 0.5 / 10)
    assert "Speed" in widget.keyframe_list.item(1).text()
    assert widget.segment_speed(0) is None


def test_copy_paste_at_playhead(app):
    widget = _widget()
    widget.select_keyframe(0)
    assert widget.copy_selected()
    widget.preview_time_spin.setValue(25.0)
    assert widget.paste_keyframe()
    pasted = widget.get_keyframes()[-1]
    assert pasted.time == pytest.approx(25.0)
    assert pasted.offset == pytest.approx(0.2)
    assert pasted.zoom == pytest.approx(1.2)
    assert pasted.easing == "smooth"


def test_snap_to_playhead_and_nudge(app):
    widget = _widget()
    widget.select_keyframe(0)
    widget.preview_time_spin.setValue(8.0)
    widget.snap_selected_to_playhead()
    assert widget.get_keyframes()[0].time == pytest.approx(8.0)
    widget.nudge_selected(0.1)
    assert widget.get_keyframes()[0].time == pytest.approx(8.1)
    widget.nudge_selected(-1.0)
    assert widget.get_keyframes()[0].time == pytest.approx(7.1)


def test_preset_moves(app):
    widget = TimelineWidget(max_time=40.0)
    widget.preview_time_spin.setValue(10.0)
    widget.apply_preset("zoom-in")
    kfs = widget.get_keyframes()
    assert len(kfs) == 2
    assert kfs[0].time == pytest.approx(10.0)
    assert kfs[1].zoom > kfs[0].zoom
    widget.apply_preset("pan-left")
    kfs = widget.get_keyframes()
    assert any(k.offset < 0 for k in kfs)
    widget.apply_preset("bogus")
    assert len(widget.get_keyframes()) == len(kfs)


def test_undo_redo(app):
    widget = TimelineWidget(max_time=40.0)
    widget.add_keyframe(KeyframePoint(5.0, 0.2, 1.2))
    widget.add_keyframe(KeyframePoint(15.0, -0.3, 1.6))
    assert widget.undo()
    assert len(widget.get_keyframes()) == 1
    assert widget.undo()
    assert widget.get_keyframes() == []
    assert not widget.undo()
    assert widget.redo()
    assert len(widget.get_keyframes()) == 1
    # New edit clears redo.
    widget.add_keyframe(KeyframePoint(20.0, 0.0, 1.0))
    assert not widget.redo()


def test_undo_restores_delete_and_edit(app):
    widget = _widget()
    widget.select_keyframe(0)
    widget.x_spin.setValue(40)
    assert widget.get_keyframes()[0].offset == pytest.approx(0.4)
    widget.undo()
    assert widget.get_keyframes()[0].offset == pytest.approx(0.2)
    widget.select_keyframe(0)
    widget.delete_selected()
    assert len(widget.get_keyframes()) == 1
    widget.undo()
    assert len(widget.get_keyframes()) == 2
