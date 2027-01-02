"""Regressions for accidental option changes and editor sizing."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication

from src.gui.main_window import MainWindow
from src.gui.preview import ClipPreview
from src.keyframe_editor import TimelineWidget


def _app():
    return QApplication.instance() or QApplication([])


def _wheel(widget):
    position = QPointF(5, 5)
    global_position = QPointF(widget.mapToGlobal(QPoint(5, 5)))
    return QWheelEvent(
        position, global_position, QPoint(0, 0), QPoint(0, 120),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.ScrollUpdate, False)


def test_mouse_wheel_does_not_change_option_values():
    app = _app()
    window = MainWindow(settings_org="Cut2ClipWheelTest",
                        settings_app="WheelTest")
    try:
        controls = (window.aspect_combo, window.duration_spin,
                    window.zoom_slider)
        before = [control.currentIndex() if hasattr(control, "currentIndex")
                  else control.value() for control in controls]
        for control in controls:
            QApplication.sendEvent(control, _wheel(control))
        app.processEvents()
        after = [control.currentIndex() if hasattr(control, "currentIndex")
                 else control.value() for control in controls]
        assert after == before
    finally:
        window.close()


def test_keyframe_editor_can_fit_normal_window_width():
    _app()
    editor = TimelineWidget()
    try:
        assert editor.minimumWidth() <= 700
        assert editor.live_preview.minimumWidth() <= 340
        editor.resize(760, 720)
        editor._update_content_direction()
        assert editor._content_layout.direction().name == "TopToBottom"
        # Regression: equal-width rows once forced a ~1434px
        # minimum, so stacking never triggered in the window
        # and the right side clipped.
        assert editor.minimumSizeHint().width() <= 700
        editor.resize(1000, 720)
        editor._update_content_direction()
        assert editor._content_layout.direction().name == "LeftToRight"
    finally:
        editor.close()


def test_main_window_maximize_and_restore_do_not_crash():
    app = _app()
    window = MainWindow(settings_org="Cut2ClipWindowTest",
                        settings_app="MaximizeTest")
    try:
        window.showMaximized()
        app.processEvents()
        assert window.isMaximized()
        window.showNormal()
        app.processEvents()
        assert not window.isMaximized()
    finally:
        window.close()


def test_clip_preview_clear_returns_to_helpful_empty_state():
    _app()
    preview = ClipPreview()
    try:
        preview._path = "old-clip.mp4"
        preview._play_button.setEnabled(True)
        preview._seek.setEnabled(True)
        preview.clear()
        assert preview.path is None
        assert preview._area._placeholder == (
            "Select a finished clip to preview.")
        assert not preview._play_button.isEnabled()
        assert not preview._seek.isEnabled()
    finally:
        preview.close()
