"""Manual keyframes: interpolation, upsert, Framer support, and a
real encode proving the framing actually varies over time."""

import subprocess

import pytest

from src.framing import Framer
from src.keyframes import interpolate_keyframes, upsert_keyframe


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


def _patch_brightness(path, at_seconds, x=200, y=960):
    """Mean brightness of a small patch at (x, y) of the frame at
    ``at_seconds``. (200, 960) sits inside the white box while the
    crop is left, and is plain black once the crop has panned
    right past it."""
    import cv2

    cap = cv2.VideoCapture(path)
    assert cap.isOpened()
    cap.set(cv2.CAP_PROP_POS_MSEC, at_seconds * 1000)
    ok, frame = cap.read()
    cap.release()
    assert ok
    patch = frame[max(0, y - 10):y + 10, max(0, x - 10):x + 10]
    return float(patch.mean())


def test_interpolate_no_keyframes_uses_defaults():
    assert interpolate_keyframes([], 5.0, 0.2, 1.1) == (0.2, 1.1)


def test_interpolate_anchors_at_slider_values_at_zero():
    # One keyframe at 5s: the clip eases from the slider framing
    # at t=0 into the keyframe, instead of starting at it.
    assert interpolate_keyframes([(5.0, -0.3, 1.2)], 0.0, 0.0, 1.0) == (0.0, 1.0)
    assert interpolate_keyframes([(5.0, -0.3, 1.2)], 2.5, 0.0, 1.0) == (-0.15, 1.1)
    assert interpolate_keyframes([(5.0, -0.3, 1.2)], 5.0, 0.0, 1.0) == (-0.3, 1.2)


def test_interpolate_holds_after_last_keyframe():
    kfs = [(2.0, 0.1, 1.0), (6.0, 0.5, 1.4)]
    assert interpolate_keyframes(kfs, 4.0, 0.0, 1.0) == pytest.approx((0.3, 1.2))
    assert interpolate_keyframes(kfs, 9.0, 0.0, 1.0) == (0.5, 1.4)


def test_interpolate_keyframe_at_zero_replaces_anchor():
    assert interpolate_keyframes([(0.0, -0.5, 1.5)], 0.0, 0.0, 1.0) == (-0.5, 1.5)
    assert interpolate_keyframes([(0.0, -0.5, 1.5)], 3.0, 0.0, 1.0) == (-0.5, 1.5)


def test_interpolate_sorts_unsorted_input():
    kfs = [(6.0, 0.5, 1.4), (2.0, 0.1, 1.0)]
    assert interpolate_keyframes(kfs, 4.0, 0.0, 1.0) == pytest.approx((0.3, 1.2))


def test_upsert_appends_and_sorts():
    out = upsert_keyframe([(5.0, -0.3, 1.2)], 8.0, 0.4, 1.0)
    assert out == [(5.0, -0.3, 1.2), (8.0, 0.4, 1.0)]


def test_upsert_merges_nearby_keyframe():
    # Dragging at nearly the same time moves the keyframe instead
    # of stacking two.
    out = upsert_keyframe([(5.0, -0.3, 1.2)], 5.2, 0.4, 1.0)
    assert out == [(5.2, 0.4, 1.0)]
    out = upsert_keyframe([(5.0, -0.3, 1.2)], 4.0, 0.4, 1.0)
    assert out == [(4.0, 0.4, 1.0), (5.0, -0.3, 1.2)]


def test_upsert_clamps_and_does_not_mutate_input():
    original = [(5.0, -0.3, 1.2)]
    # Time clamps to 0, offset to 1, zoom to 1; the keyframe at 5s
    # is too far away to merge, so it stays.
    out = upsert_keyframe(original, -1.0, 2.5, 0.5)
    assert out == [(0.0, 1.0, 1.0), (5.0, -0.3, 1.2)]
    assert original == [(5.0, -0.3, 1.2)]


def test_framer_framing_at(tmp_path):
    src = tmp_path / "src.mp4"
    _make_subject_video(str(src))
    framer = Framer(str(src), aspect="vertical", offset_frac=0.0,
                    zoom=1.0,
                    keyframes=[(2.0, 0.5, 1.5), (6.0, -0.5, 1.0)],
                    performance_mode="lite")
    assert framer._framing_at(0.0) == (0.0, 1.0)
    assert framer._framing_at(4.0) == (0.0, 1.25)
    assert framer._framing_at(6.0) == (-0.5, 1.0)
    assert framer._framing_at(9.0) == (-0.5, 1.0)


def test_reframe_with_keyframes_varies_over_time(tmp_path):
    """A real encode: crop starts left (white box visible) and
    pans right (box gone) — the framing is time-varying, not a
    whole-clip offset."""
    src = tmp_path / "src.mp4"
    _make_subject_video(str(src))
    framer = Framer(str(src), aspect="vertical",
                    keyframes=[(0.0, -1.0, 1.0), (2.0, 1.0, 1.0)],
                    performance_mode="lite")
    framer.compute_trajectory()
    out = tmp_path / "keyframed.mp4"
    framer.reframe_video(str(out))
    assert out.is_file()
    assert _patch_brightness(str(out), 0.1) > 200
    assert _patch_brightness(str(out), 1.9) < 20
