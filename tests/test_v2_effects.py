"""v2 item 5: cinematic effects — filter strings and real encodes."""

import subprocess

import pytest

from src.effects import EFFECT_PRESETS, music_audio_chain, video_filter


def test_video_filter_none():
    assert video_filter("none", 1080, 1920) is None
    assert video_filter([], 1080, 1920) is None
    assert video_filter(None, 1080, 1920) is None


def test_video_filter_single_effects():
    assert video_filter("vignette", 1080, 1920) == "vignette"
    assert video_filter("grade", 1080, 1920).startswith("eq=")
    assert video_filter("grain", 1080, 1920).startswith("noise=")
    assert "drawbox" in video_filter("letterbox", 1080, 1920)
    glow = video_filter("glow", 1080, 1920)
    assert "split=2" in glow and "blend=all_mode=screen" in glow


def test_video_filter_letterbox_scales_with_height():
    # 120 px bars on a 1920-tall frame, 68 px on a 1080-tall one.
    assert "h=120" in video_filter("letterbox", 1080, 1920)
    assert "h=68" in video_filter("letterbox", 1080, 1080)


def test_video_filter_cinematic_combines():
    combined = video_filter("cinematic", 1080, 1920)
    assert "eq=" in combined and "vignette" in combined
    assert "noise=" in combined


def test_video_filter_list():
    assert video_filter(["vignette", "grain"], 1080, 1920) == (
        "vignette,noise=alls=12:allf=t")


def test_video_filter_unknown():
    with pytest.raises(ValueError):
        video_filter("sepia", 1080, 1920)
    with pytest.raises(ValueError):
        video_filter(["vignette", "sepia"], 1080, 1920)


def test_music_audio_chain_with_voice():
    chain = music_audio_chain(0.25, True)
    assert "sidechaincompress" in chain
    assert chain.endswith("[aout]")
    assert "volume=0.25" in chain


def test_music_audio_chain_without_voice():
    assert music_audio_chain(0.3, False) == "[2:a]volume=0.3[aout]"


def test_music_audio_chain_custom_labels():
    chain = music_audio_chain(0.25, True, voice="[0:a]", music="[1:a]")
    assert "[0:a]" in chain and "[1:a]" in chain
    assert "[2:a]" not in chain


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


@pytest.mark.parametrize("preset", sorted(EFFECT_PRESETS))
def test_process_clip_with_each_effect_preset(tmp_path, preset):
    """Every preset (including glow's split/blend graph) must encode
    cleanly in the single-pass pipeline."""
    from src.pipeline import process_clip

    src = tmp_path / "src.mp4"
    _make_subject_video(str(src))
    out = tmp_path / f"{preset}.mp4"
    process_clip(str(src), str(out), do_captions=False, effects=preset,
                 performance_mode="lite")
    assert (1080, 1920) in _dims(str(out))


def _make_white_video(path, duration=2):
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error",
         "-f", "lavfi", "-i",
         f"color=c=white:size=1280x720:rate=30:duration={duration}",
         "-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}",
         "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
         "-c:a", "aac", path],
        check=True)


def _top_row_is_black(path):
    """Mean gray value of the top 10 rows of the first frame."""
    raw = subprocess.check_output(
        ["ffmpeg", "-v", "error", "-i", path, "-frames:v", "1",
         "-vf", "crop=iw:10:0:0,format=gray", "-f", "rawvideo", "-"])
    return sum(raw) / len(raw) < 16


def test_effects_without_reframe_or_captions(tmp_path):
    """Regression: do_reframe=False + effects used to copy the
    input unchanged, silently dropping the effect."""
    from src.pipeline import process_clip

    src = tmp_path / "src.mp4"
    _make_white_video(str(src))
    out = tmp_path / "letterboxed.mp4"
    process_clip(str(src), str(out), do_reframe=False,
                 do_captions=False, effects="letterbox",
                 performance_mode="lite")
    assert (1280, 720) in _dims(str(out))  # source size kept
    assert _top_row_is_black(str(out))


def test_effects_with_captions_without_reframe(tmp_path, monkeypatch):
    """Regression: the caption-only burn dropped effects."""
    from src import captions
    from src.pipeline import process_clip

    src = tmp_path / "src.mp4"
    _make_white_video(str(src))
    monkeypatch.setattr(captions, "transcribe_words",
                        lambda *a, **k: [(0.1, 0.8, "hello")])
    out = tmp_path / "captioned.mp4"
    process_clip(str(src), str(out), do_reframe=False,
                 do_captions=True, effects="letterbox",
                 performance_mode="lite")
    assert (1280, 720) in _dims(str(out))
    assert _top_row_is_black(str(out))


def test_effects_and_music_without_reframe(tmp_path):
    """Effects + music, no reframe/captions: both must land."""
    from src.pipeline import process_clip

    src = tmp_path / "src.mp4"
    _make_white_video(str(src), duration=3)
    music = tmp_path / "music.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
         "sine=frequency=880:duration=3", "-c:a", "pcm_s16le",
         str(music)], check=True)
    out = tmp_path / "mixed.mp4"
    process_clip(str(src), str(out), do_reframe=False,
                 do_captions=False, effects="letterbox",
                 music_path=str(music), performance_mode="lite")
    assert (1280, 720) in _dims(str(out))
    assert _top_row_is_black(str(out))
    streams = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type",
         "-of", "csv=p=0", str(out)], text=True).splitlines()
    assert "audio" in streams


def test_no_reframe_effects_use_source_dimensions(tmp_path, monkeypatch):
    """The effects branch can be checked without launching FFmpeg."""
    from src import pipeline

    src = tmp_path / "source.mp4"
    src.write_bytes(b"source")
    out = tmp_path / "effects.mp4"
    seen = {}

    def fake_render(input_path, output_path, video_filters, **kwargs):
        seen["video_filters"] = video_filters
        seen["kwargs"] = kwargs
        with open(output_path, "wb") as rendered:
            rendered.write(b"rendered")
        return output_path

    monkeypatch.setattr(pipeline, "_video_size", lambda _path: (1280, 720))
    monkeypatch.setattr(pipeline, "_render_effects_only", fake_render)
    pipeline.process_clip(str(src), str(out), do_reframe=False,
                          do_captions=False, effects="letterbox",
                          performance_mode="lite")
    assert "h=45" in seen["video_filters"]
    assert seen["kwargs"]["performance_mode"] == "lite"
    assert out.read_bytes() == b"rendered"


def test_caption_only_effects_are_passed_to_burn(tmp_path, monkeypatch):
    """Caption and effect filters stay in the same output encode."""
    from src import captions, pipeline

    src = tmp_path / "source.mp4"
    src.write_bytes(b"source")
    out = tmp_path / "captioned.mp4"
    seen = {}

    monkeypatch.setattr(pipeline, "_video_size", lambda _path: (1280, 720))
    monkeypatch.setattr(captions, "transcribe_words",
                        lambda *args, **kwargs: [(0.1, 0.8, "hello")])

    def fake_burn(video_path, ass_path, output_path, **kwargs):
        seen.update(kwargs)
        with open(output_path, "wb") as rendered:
            rendered.write(b"rendered")
        return output_path

    monkeypatch.setattr(captions, "burn_captions", fake_burn)
    pipeline.process_clip(str(src), str(out), do_reframe=False,
                          do_captions=True, effects="letterbox",
                          performance_mode="lite")
    assert "h=45" in seen["video_filters"]
    assert out.read_bytes() == b"rendered"
