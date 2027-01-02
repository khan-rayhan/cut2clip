"""Live preview panel beside the keyframe editor."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from src.keyframe_editor import (KeyframePoint, TimelineWidget,
                                 framing_rect)


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_framing_rect_centred_and_zoomed():
    # 1920x1080 source, 9:16 crop: full height, width 607.5.
    x, y, w, h = framing_rect(1920, 1080, 9 / 16, 0.0, 0.0, 1.0)
    assert (w, h) == pytest.approx((607.5, 1080))
    assert x == pytest.approx((1920 - 607.5) / 2)
    assert y == pytest.approx(0)
    # Zoom 2 halves the crop; X +50% shifts right, clamped inside.
    x2, _y2, w2, h2 = framing_rect(1920, 1080, 9 / 16, 0.5, 0.0, 2.0)
    assert (w2, h2) == pytest.approx((303.75, 540))
    assert x2 > x
    assert x2 + w2 <= 1920
    # Extreme offsets never leave the source.
    x3, y3, w3, h3 = framing_rect(1920, 1080, 9 / 16, 1.0, 1.0, 1.0)
    assert x3 + w3 <= 1920 and y3 + h3 <= 1080
    x4, y4, _w4, _h4 = framing_rect(1920, 1080, 9 / 16, -1.0, -1.0, 1.0)
    assert x4 >= 0 and y4 >= 0


def test_live_preview_updates_on_edit_and_scrub(app):
    widget = TimelineWidget(max_time=20.0)
    widget.add_keyframe(KeyframePoint(0.0, 0.0, 1.0))
    widget.add_keyframe(KeyframePoint(
        10.0, 0.6, 1.8, y=-0.2, easing="smooth", hold=1.0))
    # Scrub to the second keyframe: preview framing follows.
    widget.preview_time_spin.setValue(10.0)
    x, y, zoom = widget.live_preview.framing
    assert (x, y, zoom) == pytest.approx((0.6, -0.2, 1.8))
    assert widget.preview_scrub.value() == 100
    # Edit selected keyframe X: preview updates instantly.
    widget.select_keyframe(1)
    widget.x_spin.setValue(-40)
    assert widget.live_preview.framing[0] == pytest.approx(-0.4)
    # Mode/hold edits also refresh without error.
    widget.mode_combo.setCurrentIndex(
        widget.mode_combo.findData("ease-in"))
    widget.hold_spin.setValue(2.0)
    assert "Zoom" in widget.preview_label.text()


def test_live_preview_play_advances_and_frame_accepted(app):
    widget = TimelineWidget(max_time=10.0)
    widget.set_preview_frame(QImage(320, 180, QImage.Format.Format_RGB32))
    assert widget.live_preview.has_frame
    widget.set_preview_aspect(1.0)
    assert widget.live_preview.aspect == pytest.approx(1.0)
    widget.preview_time_spin.setValue(9.9)
    widget._advance_preview(0.05)
    assert widget.preview_time_spin.value() == pytest.approx(9.95)
    widget._advance_preview(0.1)  # past the end: stops at max
    assert widget.preview_time_spin.value() == pytest.approx(10.0)
    assert not widget._preview_timer.isActive()


def test_editor_layout_polished_no_clipping(app):
    widget = TimelineWidget(max_time=20.0)
    widget.add_keyframe(KeyframePoint(0.0, -0.3, 1.0))
    widget.add_keyframe(KeyframePoint(
        10.0, 0.35, 1.6, y=-0.1, easing="smooth", hold=1.0))
    widget.resize(980, 620)
    widget.show()
    app.processEvents()
    # Responsive floor and roomy clay controls. (Floor dropped
    # from 720 when action buttons stopped forcing their label
    # minimums into the grid -- smaller is the point.)
    assert widget.minimumWidth() >= 640
    assert widget.minimumHeight() >= 540
    for control in (widget.time_spin, widget.x_spin, widget.mode_combo,
                    widget.add_button, widget.apply_button):
        assert control.minimumHeight() >= 36
    # Preview panel + scrubber fully inside the widget (no clipping).
    for control in (widget.live_preview, widget.preview_scrub,
                    widget.preview_play_button, widget.keyframe_list):
        geo = control.geometry()
        assert geo.right() <= widget.width(), control
        assert geo.bottom() <= widget.height(), control
    assert widget.live_preview.width() >= 240
    widget.close()


def test_live_preview_clean_transport(app):
    widget = TimelineWidget(max_time=20.0)
    widget.add_keyframe(KeyframePoint(0.0, -0.3, 1.0))
    widget.add_keyframe(KeyframePoint(
        10.0, 0.35, 1.6, y=-0.1, easing="smooth", hold=1.0))
    widget.resize(980, 620)
    widget.show()
    app.processEvents()
    # One tidy transport: short Play, scrubber, current/total.
    assert widget.preview_play_button.text() == "Play"
    widget.preview_time_spin.setValue(7.5)
    assert widget.preview_time_label.text() == "7.5 / 20.0s"
    widget.toggle_preview_play()
    assert widget.preview_play_button.text() == "Pause"
    widget.toggle_preview_play()
    assert widget.preview_play_button.text() == "Play"
    # No duplicate "Preview at" row cluttering the editor.
    assert not widget.preview_time_spin.isVisible()
    assert not widget.preview_label.isVisible()
    # Transport stays inside the panel width, nothing clipped.
    panel_right = widget.live_preview.geometry().right()
    for control in (widget.preview_play_button,
                    widget.preview_scrub,
                    widget.preview_time_label):
        assert control.geometry().right() <= panel_right + 2
    widget.close()


def test_preview_scrubber_long_and_clean(app):
    widget = TimelineWidget(max_time=20.0)
    widget.resize(980, 620)
    widget.show()
    app.processEvents()
    # Longer scrubber: wide panel, compact Play/time, so the
    # scrub track gets most of the transport row.
    assert widget.live_preview.width() >= 320
    assert widget.preview_scrub.width() >= 170
    assert widget.preview_play_button.width() <= 72
    assert widget.preview_time_label.width() <= 68
    # Clean filled track (elapsed part pink, rest soft).
    style = widget.preview_scrub.styleSheet()
    assert "sub-page" in style and "add-page" in style
    assert widget.preview_scrub.minimumHeight() >= 28
    widget.close()


def test_apply_button_primary_pink_contrast(app):
    from collections import Counter
    widget = TimelineWidget(max_time=20.0)
    widget.resize(980, 620)
    widget.show()
    app.processEvents()
    style = widget.apply_button.styleSheet()
    # Proper primary pink + white text, all states styled --
    # not washed-out white-on-cream.
    assert "#C22E63" in style and "#FFFFFF" in style
    for state in (":hover", ":pressed", ":disabled"):
        assert state in style
    img = widget.apply_button.grab().toImage()
    colours = Counter(
        img.pixelColor(x, y).name()
        for x in range(img.width()) for y in range(img.height()))
    assert colours.most_common(1)[0][0] == "#c22e63"
    widget.close()


def test_editor_raised_and_list_box_bigger(app):
    widget = TimelineWidget(max_time=20.0)
    for t in (0.0, 5.0, 10.0, 15.0):
        widget.add_keyframe(KeyframePoint(t, 0.1, 1.2))
    widget.resize(980, 640)
    widget.show()
    app.processEvents()
    # Left editor sits higher: compact timeline strip, and the
    # keyframe list box is noticeably taller than before (104 max).
    assert widget._canvas.minimumHeight() <= 64
    assert widget.keyframe_list.minimumHeight() >= 120
    assert widget.keyframe_list.height() >= 120
    assert widget.keyframe_list.geometry().bottom() <= widget.height()
    widget.close()
