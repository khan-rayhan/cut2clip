"""v2 item 2: aspect ratio — geometry and real encodes."""

import subprocess

import pytest

from src.framing import ASPECTS, Framer, aspect_size


def _make_subject_video(path, duration=2):
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error",
         "-f", "lavfi", "-i",
         f"color=c=black:size=1280x720:rate=30:duration={duration}",
         "-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}",
         "-vf", "drawbox=x=100:y=260:w=120:h=200:color=white:t=fill",
         "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
         "-c:a", "aac", path],
        check=True)


def _dims(path):
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "stream=width,height",
         "-of", "csv=p=0", path], text=True)
    return [(int(w), int(h)) for w, h in
            (line.split(",") for line in out.strip().splitlines())]


def test_aspect_size():
    assert aspect_size("vertical") == (1080, 1920)
    assert aspect_size("square") == (1080, 1080)
    assert aspect_size("landscape") == (1920, 1080)
    with pytest.raises(ValueError):
        aspect_size("ultrawide")


def test_framer_crop_geometry(tmp_path):
    """1280x720 source: the crop follows the target aspect."""
    src = tmp_path / "src.mp4"
    _make_subject_video(str(src))
    expected = {
        "vertical": (405, 720),    # 720 * 9/16
        "square": (720, 720),      # 720 * 1/1
        "landscape": (1280, 720),  # 720 * 16/9, clamped to the frame
    }
    for aspect, (cw, ch) in expected.items():
        framer = Framer(str(src), aspect=aspect)
        assert (framer.crop_w, framer.crop_h) == (cw, ch)
        assert (framer.out_w, framer.out_h) == ASPECTS[aspect]


def test_framer_offset_zoom_clamped(tmp_path):
    src = tmp_path / "src.mp4"
    _make_subject_video(str(src))
    framer = Framer(str(src), offset_frac=2.0, zoom=0.5)
    assert framer.offset_frac == 1.0
    assert framer.zoom == 1.0
    framer = Framer(str(src), offset_frac=-0.5, zoom=1.5)
    assert framer.offset_frac == -0.5
    assert framer.zoom == 1.5


def test_reframe_each_aspect(tmp_path):
    src = tmp_path / "src.mp4"
    _make_subject_video(str(src))
    for aspect, dims in ASPECTS.items():
        framer = Framer(str(src), aspect=aspect,
                        performance_mode="lite")
        framer.compute_trajectory()
        out = tmp_path / f"{aspect}.mp4"
        framer.reframe_video(str(out))
        assert dims in _dims(str(out)), f"{aspect} gave {_dims(str(out))}"


def test_reframe_with_offset_and_zoom(tmp_path):
    src = tmp_path / "src.mp4"
    _make_subject_video(str(src))
    framer = Framer(str(src), aspect="vertical", offset_frac=0.5,
                    zoom=1.5, performance_mode="lite")
    framer.compute_trajectory()
    out = tmp_path / "reframed.mp4"
    framer.reframe_video(str(out))
    assert (1080, 1920) in _dims(str(out))
