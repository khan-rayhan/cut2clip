"""Audio extraction/separation for Cut2Clip.

Extract a finished clip's audio, split it into a voice-leaning and
a music-leaning track with FFmpeg frequency filters, mix tracks,
or replace the voice. This is a frequency split, not AI source
separation: voice keeps the speech band, music keeps the low end.
Wired into the Review panel's "Extract audio" button.

Fixed from the 100-file zip version (2026-12-16): it imported
performance helpers that do not exist, built filter graphs with
file paths as stream labels (FFmpeg rejects them), used a
non-existent ``comp`` filter, concatenated a metadata flag into
one argument, stream-copied while resampling, and referenced
undefined variables in ``replace_voice``.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from enum import Enum

from .performance import ffmpeg_timeout, run_ffmpeg


class AudioTrackType(Enum):
    VOICE = "voice"
    MUSIC = "music"
    COMBINED = "combined"


@dataclass
class AudioSpec:
    sample_rate: int = 44100
    bit_depth: int = 16
    format: str = "m4a"  # m4a (AAC) or wav (PCM)
    track_type: AudioTrackType = AudioTrackType.COMBINED
    target_dBFS: float = -20.0
    keep_original: bool = True


def _codec_args(fmt: str) -> list[str]:
    if fmt == "wav":
        return ["-c:a", "pcm_s16le"]
    return ["-c:a", "aac", "-b:a", "192k"]


def _run(cmd: list[str], label: str, output_path: str) -> str:
    try:
        result = run_ffmpeg(cmd, timeout=ffmpeg_timeout(120), label=label)
    except RuntimeError:
        raise
    if result.returncode != 0 or not os.path.isfile(output_path) \
            or os.path.getsize(output_path) == 0:
        raise RuntimeError(f"{label} failed: {result.stderr[-300:]}")
    return output_path


class AudioSeparator:
    """Audio extraction and voice/music frequency split."""

    # Speech band vs low end. acompressor is the real FFmpeg
    # compressor filter (the zip version's `comp` does not exist).
    _VOICE_FILTER = ("highpass=f=80,lowpass=f=8000,"
                     "acompressor=threshold=0.5:ratio=4:attack=10:release=250")
    _MUSIC_FILTER = ("lowpass=f=300,"
                     "acompressor=threshold=0.3:ratio=3:attack=10:release=1000")

    @staticmethod
    def extract_audio(video_path: str, output_path: str,
                      spec: AudioSpec | None = None) -> str:
        """Extract the full audio track to *output_path*."""
        spec = spec or AudioSpec()
        if not os.path.isfile(video_path):
            raise RuntimeError(f"Video not found: {video_path!r}")
        os.makedirs(os.path.dirname(os.path.abspath(output_path)),
                    exist_ok=True)
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", video_path,
               "-vn", "-ac", "2", "-ar", str(spec.sample_rate),
               *_codec_args(spec.format), output_path]
        return _run(cmd, "ffmpeg audio extract", output_path)

    @staticmethod
    def separate_voice_music(audio_path: str, output_voice: str,
                             output_music: str,
                             spec: AudioSpec | None = None) -> tuple[str, str]:
        """Split one audio track into (voice, music) files."""
        spec = spec or AudioSpec()
        if not os.path.isfile(audio_path):
            raise RuntimeError(f"Audio not found: {audio_path!r}")
        for path in (output_voice, output_music):
            os.makedirs(os.path.dirname(os.path.abspath(path)),
                        exist_ok=True)
        graph = (f"[0:a]asplit=2[v][m];"
                 f"[v]{AudioSeparator._VOICE_FILTER},"
                 f"aresample={spec.sample_rate}[voice];"
                 f"[m]{AudioSeparator._MUSIC_FILTER},"
                 f"aresample={spec.sample_rate}[music]")
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", audio_path,
               "-filter_complex", graph,
               "-map", "[voice]", *_codec_args(spec.format), output_voice,
               "-map", "[music]", *_codec_args(spec.format), output_music]
        _run(cmd, "ffmpeg audio separation", output_voice)
        if not os.path.isfile(output_music) \
                or os.path.getsize(output_music) == 0:
            raise RuntimeError("ffmpeg audio separation produced no "
                               "music track")
        return output_voice, output_music

    @staticmethod
    def mix_audio(voice_path: str, music_path: str, output_path: str,
                  music_volume: float = 0.25,
                  mix_mode: str = "under") -> str:
        """Mix music under (ducked) or over a voice track."""
        volume = max(0.0, min(1.0, float(music_volume)))
        if mix_mode == "under":
            # Sidechain: the voice ducks the music while speaking.
            graph = (f"[1:a]volume={volume}[music];"
                     f"[music][0:a]sidechaincompress="
                     f"threshold=0.04:ratio=6:attack=200:release=500[ducked];"
                     f"[0:a][ducked]amix=inputs=2:duration=first:"
                     f"normalize=0[aout]")
        else:
            graph = (f"[1:a]volume={volume}[music];"
                     f"[0:a][music]amix=inputs=2:duration=first:"
                     f"normalize=0[aout]")
        cmd = ["ffmpeg", "-y", "-v", "error",
               "-i", voice_path, "-i", music_path,
               "-filter_complex", graph, "-map", "[aout]",
               "-c:a", "aac", "-b:a", "192k", output_path]
        return _run(cmd, "ffmpeg audio mix", output_path)

    @staticmethod
    def replace_voice(original_audio: str, new_voice_audio: str,
                      output_path: str, duck_new: bool = True) -> str:
        """Replace the voice in *original_audio* with a new track.

        The original's low end (music bed) is kept; the new voice
        sits on top, ducked under nothing but level-matched when
        ``duck_new`` is set. Without it, only the new voice is kept.
        """
        if duck_new:
            graph = (f"[0:a]lowpass=f=300[bed];"
                     f"[1:a]volume=0.9[voice];"
                     f"[bed][voice]amix=inputs=2:duration=first:"
                     f"normalize=0[aout]")
        else:
            graph = "[1:a]anull[aout]"
        cmd = ["ffmpeg", "-y", "-v", "error",
               "-i", original_audio, "-i", new_voice_audio,
               "-filter_complex", graph, "-map", "[aout]",
               "-c:a", "aac", "-b:a", "192k", output_path]
        return _run(cmd, "ffmpeg voice replace", output_path)


def extract_clip_audio(clip_path: str, output_dir: str | None = None,
                       spec: AudioSpec | None = None) -> dict:
    """Extract full + voice + music tracks beside a clip.

    Returns {"full": path, "voice": path|None, "music": path|None}.
    """
    spec = spec or AudioSpec()
    output_dir = output_dir or os.path.dirname(os.path.abspath(clip_path))
    os.makedirs(output_dir, exist_ok=True)
    base = os.path.splitext(os.path.basename(clip_path))[0]
    ext = spec.format
    full = os.path.join(output_dir, f"{base}_full.{ext}")
    result: dict = {"full": AudioSeparator.extract_audio(clip_path, full, spec),
                    "voice": None, "music": None}
    if spec.track_type in (AudioTrackType.VOICE, AudioTrackType.COMBINED,
                           AudioTrackType.MUSIC):
        voice = os.path.join(output_dir, f"{base}_voice.{ext}")
        music = os.path.join(output_dir, f"{base}_music.{ext}")
        AudioSeparator.separate_voice_music(full, voice, music, spec)
        result["voice"] = voice
        result["music"] = music
    return result
