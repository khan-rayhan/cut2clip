"""v2 item 3: caption language — Whisper language passthrough."""

import sys
import types

from src import captions


def _install_fake_whisper(monkeypatch, seen):
    class FakeModel:
        def __init__(self, *args, **kwargs):
            pass

        def transcribe(self, path, word_timestamps=True, beam_size=1,
                       language=None):
            seen["language"] = language

            class Segment:
                words = []

            return ([Segment()], None)

    fake_mod = types.ModuleType("faster_whisper")
    fake_mod.WhisperModel = FakeModel
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_mod)
    monkeypatch.setattr(captions, "_WHISPER_CACHE_KEY", None)
    monkeypatch.setattr(captions, "_WHISPER_CACHE_MODEL", None)


def test_transcribe_words_passes_language(monkeypatch):
    seen = {}
    _install_fake_whisper(monkeypatch, seen)
    captions.transcribe_words("x.mp4", model="tiny", device="cpu",
                              language="bn")
    assert seen["language"] == "bn"


def test_transcribe_words_auto_is_none(monkeypatch):
    seen = {}
    _install_fake_whisper(monkeypatch, seen)
    captions.transcribe_words("x.mp4", model="tiny", device="cpu")
    assert seen["language"] is None


def test_transcribe_language_changes_cache_key(monkeypatch):
    """A different language must not reuse the auto-detect model:
    the cache key includes the language."""
    seen = {}
    _install_fake_whisper(monkeypatch, seen)
    captions.transcribe_words("x.mp4", model="tiny", device="cpu",
                              language="en")
    first_key = captions._WHISPER_CACHE_KEY
    captions.transcribe_words("x.mp4", model="tiny", device="cpu",
                              language="bn")
    assert captions._WHISPER_CACHE_KEY != first_key
    assert seen["language"] == "bn"


def test_words_to_ass_play_res(tmp_path):
    out = tmp_path / "c.ass"
    captions.words_to_ass([(0.1, 0.8, "hello")], str(out),
                          play_res=(1080, 1080))
    text = out.read_text(encoding="utf-8")
    assert "PlayResX: 1080" in text
    assert "PlayResY: 1080" in text
    # MarginV scales with height: 260 * 1080 / 1920 = 146.
    assert ",146,1" in text


def test_words_to_ass_default_is_vertical(tmp_path):
    out = tmp_path / "c.ass"
    captions.words_to_ass([(0.1, 0.8, "hello")], str(out))
    text = out.read_text(encoding="utf-8")
    assert "PlayResX: 1080" in text
    assert "PlayResY: 1920" in text
    assert ",260,1" in text
