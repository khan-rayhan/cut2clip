"""Extended keyframe editor: easing modes, Y, hold, list editing."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from src.keyframe_editor import KeyframePoint, TimelineWidget
from src.keyframes import (ease_fraction, interpolate_framing,
                           normalize_keyframe, upsert_keyframe)


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_easing_modes_shape_the_fraction():
    assert ease_fraction(0.5, "linear") == pytest.approx(0.5)
    assert ease_fraction(0.5, "smooth") == pytest.approx(0.5)
    assert ease_fraction(0.5, "ease-in") < 0.5
    assert ease_fraction(0.5, "ease-out") > 0.5
    assert ease_fraction(0.5, "ease-in-out") == pytest.approx(0.5)
    assert ease_fraction(0.5, "bogus") == pytest.approx(0.5)


def test_normalize_legacy_and_extended_keyframes():
    assert normalize_keyframe((5.0, 0.2, 1.2)) == (
        5.0, 0.2, 1.2, 0.0, "linear", 0.0)
    assert normalize_keyframe(
        (5.0, 2.0, 0.5, -2.0, "smooth", -1.0)) == (
        5.0, 1.0, 1.0, -1.0, "smooth", 0.0)


def test_interpolate_framing_includes_y_easing_and_hold():
    kfs = [(0.0, 0.0, 1.0, 0.0, "linear", 2.0),
           (6.0, 0.6, 1.6, -0.4, "ease-in", 0.0)]
    # Hold: still at the first keyframe 1.5s in.
    assert interpolate_framing(kfs, 1.5) == (0.0, 0.0, 1.0)
    # Halfway through the moving part (2s..6s), ease-in lags.
    x, y, zoom = interpolate_framing(kfs, 4.0)
    assert 0.0 < x < 0.3
    assert -0.2 < y < 0.0
    assert 1.0 < zoom < 1.3
    assert interpolate_framing(kfs, 6.0) == pytest.approx((0.6, -0.4, 1.6))


def test_upsert_extended_values():
    out = upsert_keyframe([], 5.0, 0.2, 1.2, y=-0.1,
                          easing="smooth", hold=0.5)
    assert out == [(5.0, 0.2, 1.2, -0.1, "smooth", 0.5)]


def test_editor_list_edit_duplicate_delete_reset(app):
    widget = TimelineWidget(max_time=40.0)
    widget.add_keyframe(KeyframePoint(
        5.0, 0.2, 1.2, y=-0.1, easing="smooth", hold=0.5))
    widget.add_keyframe(KeyframePoint(15.0, -0.3, 1.0))
    assert widget.keyframe_list.count() == 2
    row = widget.keyframe_list.item(0).text()
    for text in ("5.0s", "X +20%", "Y -10%", "Zoom 120%", "Smooth",
                 "Hold 0.5s"):
        assert text in row
    # Edit selected through the detail controls.
    widget.select_keyframe(0)
    widget.x_spin.setValue(40)
    widget.mode_combo.setCurrentIndex(
        widget.mode_combo.findData("ease-out"))
    edited = widget.get_keyframes()[0]
    assert edited.offset == pytest.approx(0.4)
    assert edited.easing == "ease-out"
    # Duplicate, delete, reset.
    widget.duplicate_selected()
    assert len(widget.get_keyframes()) == 3
    widget.delete_selected()
    assert len(widget.get_keyframes()) == 2
    widget.clear_all()
    assert widget.get_keyframes() == []
    assert widget.keyframe_list.count() == 0
    widget.close()


def test_editor_interpolation_preview_values(app):
    widget = TimelineWidget(max_time=40.0)
    widget.set_keyframes([
        KeyframePoint(0.0, 0.0, 1.0),
        KeyframePoint(10.0, 0.5, 1.5, y=0.2)])
    widget.preview_time_spin.setValue(5.0)
    text = widget.preview_label.text()
    assert "5.0s" in text and "X +25%" in text
    assert "Y +10%" in text and "Zoom 125%" in text
    widget.close()


def test_editor_apply_signal_and_accessible_controls(app):
    widget = TimelineWidget(max_time=40.0)
    seen = []
    widget.apply_requested.connect(lambda: seen.append(True))
    widget.apply_button.click()
    assert seen == [True]
    for control in (widget.add_button, widget.duplicate_button,
                    widget.delete_button, widget.reset_button,
                    widget.apply_button, widget.keyframe_list,
                    widget.mode_combo):
        assert control.accessibleName()
        assert control.minimumHeight() >= 32 or control is widget.keyframe_list
    widget.close()
