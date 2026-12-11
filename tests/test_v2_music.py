"""v2 item 6: background music — mix, ducking, and the music-only path."""

import subprocess

import numpy as np
import pytest

from src.pipeline import process_clip


def _make_subject_video(path, duration=5):
    """1280x720 with a steady 440 Hz tone as the 'voice'."""
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error",
         "-f", "lavfi", "-i",
         f"color=c=black:size=1280x720:rate=30:duration={duration}",
         "-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}",
         "-vf", "drawbox=x=100:y=260:w=120:h=200:color=white:t=fill",
         "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
         "-c:a", "aac", path],
        check=True)


def _make_music(path, duration=5, freq=880):
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error",
         "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={duration}",
         "-c:a", "pcm_s16le", path],
        check=True)


def _dims(path):
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "stream=width,height",
         "-of", "csv=p=0", path], text=True)
    return [(int(w), int(h)) for w, h in
            (line.split(",") for line in out.strip().splitlines())]


def _streams(path):
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type",
         "-of", "csv=p=0", path], text=True)
    return out.splitlines()


def _band_energy(path, freq, sample_rate=16000):
    """Energy near *freq* in the decoded audio (1 s window)."""
    raw = subprocess.check_output(
        ["ffmpeg", "-v", "error", "-i", path, "-vn", "-ac", "1",
         "-ar", str(sample_rate), "-f", "f32le", "-"])
    samples = np.frombuffer(raw, dtype=np.float32)
    seg = samples[sample_rate:2 * sample_rate]  # seconds 1..2
    spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg))))
    freqs = np.fft.rfftfreq(len(seg), 1 / sample_rate)
    band = spec[(freqs > freq - 25) & (freqs < freq + 25)]
    return float(band.max()) if len(band) else 0.0


def test_process_clip_with_music_mixes_both_tracks(tmp_path):
    src = tmp_path / "src.mp4"
    _make_subject_video(str(src))
    music = tmp_path / "music.wav"
    _make_music(str(music))
    out = tmp_path / "mixed.mp4"
    process_clip(str(src), str(out), do_captions=False,
                 music_path=str(music), music_volume=0.5,
                 performance_mode="lite")
    assert (1080, 1920) in _dims(str(out))
    assert "audio" in _streams(str(out))
    # Both the 440 Hz voice and the 880 Hz music must be audible in
    # the mix — the music is not just dropped, and the voice is not
    # replaced by it.
    voice = _band_energy(str(out), 440)
    track = _band_energy(str(out), 880)
    assert voice > 0, "voice tone missing from the mix"
    assert track > 0.05 * voice, "music tone missing from the mix"


def test_process_clip_music_with_video_only_source(tmp_path):
    """No voice track: the music plays on its own."""
    silent = tmp_path / "silent.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
         "color=c=black:size=1280x720:rate=30:duration=3",
         "-vf", "drawbox=x=100:y=260:w=120:h=200:color=white:t=fill",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", str(silent)],
        check=True)
    music = tmp_path / "music.wav"
    _make_music(str(music), duration=3)
    out = tmp_path / "mixed.mp4"
    process_clip(str(silent), str(out), do_captions=False,
                 music_path=str(music), performance_mode="lite")
    assert "audio" in _streams(str(out))
    assert _band_energy(str(out), 880) > 0


def test_process_clip_music_missing_file(tmp_path):
    src = tmp_path / "src.mp4"
    _make_subject_video(str(src), duration=2)
    with pytest.raises(ValueError):
        process_clip(str(src), str(tmp_path / "out.mp4"),
                     do_captions=False,
                     music_path=str(tmp_path / "nope.wav"))


def test_process_clip_music_only_path(tmp_path):
    """No reframe, no captions: the music still lands (video copied)."""
    src = tmp_path / "src.mp4"
    _make_subject_video(str(src), duration=3)
    music = tmp_path / "music.wav"
    _make_music(str(music), duration=3)
    out = tmp_path / "mixed.mp4"
    process_clip(str(src), str(out), do_reframe=False, do_captions=False,
                 music_path=str(music))
    assert (1280, 720) in _dims(str(out))  # video stream-copied
    assert "audio" in _streams(str(out))
    assert _band_energy(str(out), 880) > 0


def test_burn_captions_with_music(tmp_path, monkeypatch):
    """The captions-only path mixes music in the same single pass."""
    from src import captions

    src = tmp_path / "src.mp4"
    _make_subject_video(str(src), duration=3)
    ass = tmp_path / "c.ass"
    captions.words_to_ass([(0.1, 0.8, "hello")], str(ass))
    music = tmp_path / "music.wav"
    _make_music(str(music), duration=3)
    out = tmp_path / "captioned.mp4"
    captions.burn_captions(str(src), str(ass), str(out),
                           performance_mode="lite",
                           music_path=str(music), music_volume=0.3)
    assert (1280, 720) in _dims(str(out))
    assert "audio" in _streams(str(out))
    assert _band_energy(str(out), 880) > 0
