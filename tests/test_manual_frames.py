"""Manual video + webcam frame layout editor and render."""

import os
import subprocess

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage, QMouseEvent
from PySide6.QtWidgets import QApplication

from src.manual_frames import (PRESETS, FrameRect, ManualFramesEditor,
                               ManualLayout, apply_preset,
                               ffmpeg_filter_graph)


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    yield application
    for widget in application.topLevelWidgets():
        widget.close()
        widget.deleteLater()
    application.processEvents()
    application.quit()
    application.processEvents()


def test_rect_clamps_inside_and_min_size():
    r = FrameRect(0.9, -0.2, 0.5, 2.0)
    assert r.x + r.w <= 1.0 and r.y >= 0.0 and r.y + r.h <= 1.0
    tiny = FrameRect(0.5, 0.5, 0.0, 0.0)
    assert tiny.w >= 0.05 and tiny.h >= 0.05


def test_presets_split_pip_full():
    layout = apply_preset(ManualLayout(), "split_top_bottom")
    assert layout.enabled and layout.webcam.enabled
    assert layout.video.dest.y == 0.0
    assert layout.webcam.dest.y == pytest.approx(layout.video.dest.h)
    assert layout.webcam.dest.y + layout.webcam.dest.h == pytest.approx(1.0)

    pip = apply_preset(ManualLayout(), "pip_bottom_right")
    assert pip.video.dest.w == 1.0 and pip.video.dest.h == 1.0
    assert pip.webcam.dest.x > 0.5 and pip.webcam.dest.y > 0.5

    full = apply_preset(ManualLayout(), "full")
    assert not full.webcam.enabled
    assert full.video.dest == FrameRect(0, 0, 1, 1)
    assert set(PRESETS) >= {"full", "split_top_bottom",
                            "split_bottom_top", "pip_top_left",
                            "pip_top_right", "pip_bottom_left",
                            "pip_bottom_right"}
    with pytest.raises(ValueError):
        apply_preset(ManualLayout(), "nope")


def test_layout_dict_round_trip():
    layout = apply_preset(ManualLayout(), "pip_top_right")
    layout.webcam.source = FrameRect(0.7, 0.0, 0.3, 0.4)
    again = ManualLayout.from_dict(layout.to_dict())
    assert again.to_dict() == layout.to_dict()
    assert ManualLayout.from_dict(None).enabled is False
    assert ManualLayout.from_dict({"junk": 1}).video.dest.w == 1.0


def test_ffmpeg_graph_split_crop_overlay():
    layout = apply_preset(ManualLayout(), "split_top_bottom")
    graph = ffmpeg_filter_graph(layout, 1080, 1920)
    assert "split=2" in graph
    assert graph.count("crop=") == 2
    assert graph.count("overlay=") == 2
    assert "scale=1080:1056" in graph  # video top panel (55%)
    # Full preset: one crop, no webcam overlay chain.
    full = ffmpeg_filter_graph(apply_preset(ManualLayout(), "full"),
                               1080, 1920)
    assert "split=2" not in full and full.count("overlay=") == 1


def test_editor_numeric_and_preset_edit(app):
    editor = ManualFramesEditor()
    editor.preset_combo.setCurrentIndex(
        editor.preset_combo.findData("pip_bottom_left"))
    layout = editor.layout()
    assert layout.enabled and layout.webcam.enabled
    assert layout.webcam.dest.x < 0.1
    # Numeric dest edit for the webcam layer.
    editor.layer_combo.setCurrentIndex(
        editor.layer_combo.findData("webcam"))
    editor.dest_x.setValue(10)
    editor.dest_w.setValue(40)
    assert editor.layout().webcam.dest.x == pytest.approx(0.10)
    assert editor.layout().webcam.dest.w == pytest.approx(0.40)
    # Source crop numeric edit (facecam region in the source).
    editor.src_x.setValue(65)
    editor.src_w.setValue(35)
    assert editor.layout().webcam.source.x == pytest.approx(0.65)
    # Apply button emits.
    seen = []
    editor.apply_requested.connect(lambda: seen.append(True))
    editor.apply_button.click()
    assert seen == [True]


def test_editor_canvas_drag_moves_and_resizes(app):
    editor = ManualFramesEditor()
    editor.resize(900, 700)
    editor.show()
    app.processEvents()
    canvas = editor.canvas
    rect = canvas.output_rect()
    # Webcam PiP bottom-right centre, drag it left/up.
    layout = editor.layout()
    cx = rect.x() + (layout.webcam.dest.x + layout.webcam.dest.w / 2) \
        * rect.width()
    cy = rect.y() + (layout.webcam.dest.y + layout.webcam.dest.h / 2) \
        * rect.height()
    before = (layout.webcam.dest.x, layout.webcam.dest.y)

    def mouse(kind, x, y):
        return QMouseEvent(kind, QPointF(x, y),
                           Qt.MouseButton.LeftButton,
                           Qt.MouseButton.LeftButton,
                           Qt.KeyboardModifier.NoModifier)

    canvas.mousePressEvent(mouse(QMouseEvent.Type.MouseButtonPress, cx, cy))
    canvas.mouseMoveEvent(mouse(QMouseEvent.Type.MouseMove,
                                cx - rect.width() * 0.2,
                                cy - rect.height() * 0.1))
    canvas.mouseReleaseEvent(
        mouse(QMouseEvent.Type.MouseButtonRelease, cx, cy))
    after = editor.layout().webcam.dest
    assert after.x < before[0] - 0.1
    assert after.y < before[1] - 0.05
    assert editor.selected_layer == "webcam"
    # Source mode: canvas shows source rects for crop selection.
    editor.mode_combo.setCurrentIndex(
        editor.mode_combo.findData("source"))
    assert canvas.mode == "source"
    editor.close()
    editor.deleteLater()
    app.processEvents()


def test_editor_stacks_narrow_and_drag_still_maps(app):
    editor = ManualFramesEditor()
    try:
        # Side-by-side minimum was 590px (canvas 280 + side 300),
        # which clipped the Frame page in a ~820px window. The
        # editor must report a stacked minimum and reflow.
        assert editor.minimumSizeHint().width() <= 400
        editor.resize(480, 1100)
        editor.show()
        app.processEvents()
        assert editor._stacked is True
        assert editor._body_layout.direction().name == "TopToBottom"
        # Canvas and controls each take the full editor width.
        assert editor.canvas.width() == editor.width()
        assert editor._side.width() == editor.width()
        # Dragging after the reflow still maps pixels to the
        # same fractions (canvas geometry is self-contained).
        canvas = editor.canvas
        rect = canvas.output_rect()
        layout = editor.layout()
        cx = rect.x() + (layout.webcam.dest.x
                         + layout.webcam.dest.w / 2) * rect.width()
        cy = rect.y() + (layout.webcam.dest.y
                         + layout.webcam.dest.h / 2) * rect.height()
        before = (layout.webcam.dest.x, layout.webcam.dest.y)

        def mouse(kind, x, y):
            return QMouseEvent(kind, QPointF(x, y),
                               Qt.MouseButton.LeftButton,
                               Qt.MouseButton.LeftButton,
                               Qt.KeyboardModifier.NoModifier)

        canvas.mousePressEvent(
            mouse(QMouseEvent.Type.MouseButtonPress, cx, cy))
        canvas.mouseMoveEvent(
            mouse(QMouseEvent.Type.MouseMove,
                  cx - rect.width() * 0.2, cy))
        canvas.mouseReleaseEvent(
            mouse(QMouseEvent.Type.MouseButtonRelease, cx, cy))
        after = editor.layout().webcam.dest
        assert after.x == pytest.approx(before[0] - 0.2, abs=0.02)
        assert after.y == pytest.approx(before[1], abs=0.02)
        # Back to wide: side-by-side again.
        editor.resize(1000, 800)
        app.processEvents()
        assert editor._stacked is False
        assert editor._body_layout.direction().name == "LeftToRight"
    finally:
        editor.close()
        editor.deleteLater()
        app.processEvents()


def test_editor_frame_image_and_aspect(app):
    editor = ManualFramesEditor()
    img = QImage(320, 180, QImage.Format.Format_RGB32)
    img.fill(Qt.GlobalColor.darkCyan)
    editor.set_frame_image(img)
    assert editor.canvas.frame_image is not None
    editor.set_aspect(1.0)
    assert editor.canvas.aspect == pytest.approx(1.0)


def test_pipeline_manual_layout_render(tmp_path):
    """Real ffmpeg split/overlay render of a tiny synthetic clip:
    red main area, green facecam corner in the source."""
    from src.pipeline import process_clip

    src = tmp_path / "src.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error",
         "-f", "lavfi", "-i",
         "color=c=red:s=640x360:r=10:d=1,"
         "drawbox=x=448:y=0:w=192:h=144:color=green:t=fill",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
         "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
         "-c:a", "aac", str(src)], check=True)
    layout = apply_preset(ManualLayout(), "split_top_bottom")
    layout.webcam.source = FrameRect(0.7, 0.0, 0.3, 0.4)
    out = tmp_path / "out.mp4"
    process_clip(str(src), str(out), do_captions=False,
                 manual_layout=layout.to_dict(), log=lambda *_: None)
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height", "-of", "csv=p=0",
         str(out)], capture_output=True, text=True, check=True)
    assert probe.stdout.strip() == "1080,1920"
    # Bottom panel centre should be the green facecam crop.
    frame = tmp_path / "frame.png"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(out),
                    "-frames:v", "1", str(frame)], check=True)
    img = QImage(str(frame))
    bottom = img.pixelColor(540, 1500)
    top = img.pixelColor(540, 300)
    assert bottom.green() > 100 and bottom.red() < 100
    assert top.red() > 100 and top.green() < 100
