"""Auto-captioning for Phase 3: faster-whisper word timestamps
turned into pop-up ASS subtitles, burned in with FFmpeg.

Styles (``words_to_ass(..., style=...)``; Hormozi is the default):

- ``hormozi`` — big bold words low on the frame, the current word
  in yellow, the rest white, thick black outline.
- ``tiktok`` — each word cycles through bright pink / yellow /
  cyan / green, and the current word pops bigger.
- ``karaoke`` — the current word is bright white and pops bigger,
  the words not yet sung are dimmed grey.
- ``neon`` — bold white words with a thick cyan outline glow, the
  current word in magenta.
- ``mrbeast`` — extra-large bold white, current word green and popped.
- ``minimal`` — smaller clean white, thin outline, no pop.
- ``bangla`` — bold Bangla-capable font (Nirmala UI on Windows),
  current word yellow.
- ``outline_pop`` — pink current word, thick white outline, popped.
- ``gradient`` — solid-colour fallback: each word wears the next
  colour of a pink-to-yellow ramp (ASS has no per-word gradient).
- ``custom`` — the user's own values (font, size, colours, outline,
  glow) via ``words_to_ass(..., style="custom", custom_style=...)``;
  the current word wears the highlight colour, like Hormozi.

Words are grouped into lines of at most three so the eye never has
to scan far; each word gets its own event, shown for exactly that
word's timespan.
"""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
import threading
import urllib.parse
import urllib.request
from dataclasses import dataclass

from .performance import ffmpeg_timeout, run_ffmpeg

# ASS colours are &HBBGGRR&.
CAPTION_STYLES = ("hormozi", "mrbeast", "tiktok", "karaoke", "neon",
                  "minimal", "bangla", "outline_pop", "gradient")

# A true per-word colour gradient is not native ASS: a word can
# only wear one colour (plus a blur/outline). Layered clips could
# fake one, but that would need a second encode pass, so gradients
# are deliberately not offered — see CustomCaptionStyle.
_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")


def hex_to_ass(hex_colour: str) -> str:
    """``#RRGGBB`` (or ``RRGGBB``) to ASS ``&HBBGGRR&``."""
    match = _HEX_RE.match(str(hex_colour).strip())
    if not match:
        raise ValueError(
            f"Bad colour {hex_colour!r}; expected #RRGGBB")
    rr, gg, bb = match.group(1)[0:2], match.group(1)[2:4], match.group(1)[4:6]
    return f"&H00{bb}{gg}{rr}&".upper()


def ass_to_hex(ass_colour: str) -> str:
    """ASS ``&HBBGGRR&`` back to ``#RRGGBB``."""
    match = re.match(r"^&H00([0-9a-fA-F]{2})([0-9a-fA-F]{2})([0-9a-fA-F]{2})&$",
                     str(ass_colour).strip())
    if not match:
        raise ValueError(f"Bad ASS colour {ass_colour!r}")
    bb, gg, rr = match.groups()
    return f"#{rr}{gg}{bb}".upper()


@dataclass
class CustomCaptionStyle:
    """User-chosen caption values for style "custom".

    Colours are ``#RRGGBB`` hex. ``blur`` is the ASS ``\\blur``
    value: 0 is off, higher numbers soften the whole line into a
    glow (the outline stays crisp). A per-word colour gradient is
    NOT supported: ASS gives each word one colour, so gradients
    are left out rather than faked."""
    font: str = "Arial"
    size: int = 64
    primary: str = "#FFFFFF"
    highlight: str = "#FFFF00"
    outline: str = "#000000"
    outline_width: int = 4
    shadow: int = 0
    blur: float = 0.0


def _normalise_custom(custom_style) -> CustomCaptionStyle:
    """Accept None, a dict, or a CustomCaptionStyle; return a
    CustomCaptionStyle with safe values. Colours stay ``#RRGGBB``
    hex here; the ASS conversion happens where the Style line and
    the ``\\c`` overrides are built."""
    if custom_style is None:
        return CustomCaptionStyle()
    if isinstance(custom_style, CustomCaptionStyle):
        raw = dict(custom_style.__dict__)
    elif isinstance(custom_style, dict):
        raw = dict(custom_style)
    else:
        raise ValueError(
            f"custom_style must be a dict or CustomCaptionStyle, "
            f"got {type(custom_style).__name__}")

    def _hex(value, default):
        # hex_to_ass validates; the stored form is "#RRGGBB".
        hex_to_ass(value or default)
        return "#" + _HEX_RE.match(str(value or default).strip()).group(1).upper()

    font = str(raw.get("font") or "Arial")
    font = font.replace(",", "").replace("{", "").replace("}", "").strip()
    return CustomCaptionStyle(
        font=font or "Arial",
        size=max(8, min(200, int(raw.get("size") or 64))),
        primary=_hex(raw.get("primary"), "#FFFFFF"),
        highlight=_hex(raw.get("highlight"), "#FFFF00"),
        outline=_hex(raw.get("outline"), "#000000"),
        outline_width=max(0, min(20, int(raw.get("outline_width") or 0))),
        shadow=max(0, min(10, int(raw.get("shadow") or 0))),
        blur=max(0.0, min(10.0, float(raw.get("blur") or 0.0))),
    )

# Reuse one Whisper model across sequential clips. Re-loading the model for
# every clip adds substantial startup latency and disk/RAM churn.
_WHISPER_CACHE_KEY = None
_WHISPER_CACHE_MODEL = None
_WHISPER_CACHE_LOCK = threading.Lock()

# What the last transcribe_words() call actually ran on, so the GUI
# can show the real backend in the Settings tab ("Active backend")
# instead of just the setting. Set inside transcribe_words() after
# the "auto" resolution; None until the first transcription.
# {"device": "cuda" | "cpu", "compute_type": "float16" | "int8"}
_LAST_RESOLVED_DEVICE: dict | None = None


def last_resolved_device() -> dict | None:
    """The backend the last transcribe_words() call resolved to, or
    None before any transcription has run. A copy, so callers
    cannot mutate the stored record."""
    return dict(_LAST_RESOLVED_DEVICE) if _LAST_RESOLVED_DEVICE else None


# Whisper model pre-download with real MB progress. faster-whisper's
# own first-run download inside WhisperModel() reports nothing, so
# the progress bar froze there on Rayhan's PC (2026-11-24) — the
# model is pre-downloaded here instead, with progress, before the
# model is constructed. The files land in the huggingface_hub cache
# layout (next to faster-whisper's own snapshot folders), so a model
# downloaded here is reused instantly by later runs.
_WHISPER_REPO_TEMPLATE = "Systran/faster-whisper-{model}"
_WHISPER_REQUIRED_FILES = ("config.json", "model.bin", "tokenizer.json")
# Our own snapshot folder inside the HF cache layout. It is checked
# first by the cache lookup, so a model downloaded here is found
# before any huggingface_hub snapshot folder.
_WHISPER_LOCAL_SNAPSHOT = "cut2clip"
_MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_MODEL_DOWNLOAD_ERROR = (
    "Whisper model {model!r} is not cached and could not be downloaded: "
    "{reason}. Connect to the internet once so the model can download, "
    "then retry.")


def _hub_cache_dir() -> str:
    """The huggingface_hub cache dir (``.../hub``), honouring
    HF_HUB_CACHE / HF_HOME the way huggingface_hub and doctor.py
    do. Read at call time so tests can point it at a temp dir."""
    override = os.environ.get("HF_HUB_CACHE")
    if override:
        return override
    home = os.environ.get("HF_HOME")
    if home:
        return os.path.join(home, "hub")
    return os.path.join(os.path.expanduser("~"), ".cache",
                        "huggingface", "hub")


def _model_snapshot_dirs(model: str) -> list[str]:
    """Existing snapshot folders for a faster-whisper model: ours
    first, then huggingface_hub's own (newest first)."""
    snapshots = os.path.join(
        _hub_cache_dir(), "models--Systran--faster-whisper-" + model,
        "snapshots")
    dirs = []
    local = os.path.join(snapshots, _WHISPER_LOCAL_SNAPSHOT)
    if os.path.isdir(local):
        dirs.append(local)
    if os.path.isdir(snapshots):
        others = sorted(
            (os.path.join(snapshots, name) for name in os.listdir(snapshots)
             if name != _WHISPER_LOCAL_SNAPSHOT
             and os.path.isdir(os.path.join(snapshots, name))),
            key=lambda p: os.path.getmtime(p), reverse=True)
        dirs.extend(others)
    return dirs


def _snapshot_is_complete(directory: str) -> bool:
    """True when a snapshot folder holds everything WhisperModel
    needs: config, weights, tokenizer and a vocabulary file
    (``vocabulary.txt`` or ``vocabulary.json``)."""
    names = set(os.listdir(directory)) if os.path.isdir(directory) else set()
    has_vocab = ("vocabulary.txt" in names
                 or "vocabulary.json" in names)
    return all(f in names for f in _WHISPER_REQUIRED_FILES) and has_vocab


def _find_cached_model(model: str) -> str | None:
    """A complete cached copy of *model*, or None. No network, no
    delay — this is what makes repeat runs (and offline runs with a
    cached model) instant."""
    for directory in _model_snapshot_dirs(model):
        if _snapshot_is_complete(directory):
            return directory
    return None


def _repo_files(model: str) -> list[tuple[str, int | None]]:
    """``(filename, size-or-None)`` for the files a faster-whisper
    model needs, from the Hub API. ``.gitattributes`` and the README
    are skipped — WhisperModel never reads them. Raises RuntimeError
    with the clear offline message when the Hub cannot be reached."""
    repo_id = _WHISPER_REPO_TEMPLATE.format(model=model)
    try:
        from huggingface_hub import HfApi
        info = HfApi().model_info(repo_id, files_metadata=True)
        siblings = [(s.rfilename, getattr(s, "size", None))
                    for s in info.siblings]
    except Exception:
        try:
            from huggingface_hub import list_repo_files
            siblings = [(name, None) for name in list_repo_files(repo_id)]
        except Exception as exc:
            raise RuntimeError(_MODEL_DOWNLOAD_ERROR.format(
                model=model,
                reason=f"could not list the model files on "
                       f"huggingface.co ({exc})")) from exc
    wanted = [(name, size) for name, size in siblings
              if not name.startswith(".") and name != "README.md"]
    if not wanted:
        raise RuntimeError(_MODEL_DOWNLOAD_ERROR.format(
            model=model, reason="the model has no downloadable files"))
    return wanted


def _download_file(url: str, dest: str, expected_size: int | None,
                   progress_cb, state: dict) -> None:
    """Download one file in 1 MB chunks to a temp file, then
    atomically rename it into place. ``state`` tracks total bytes
    downloaded across files so progress spans the whole model.
    A failure (or a size mismatch) removes the temp file, so no
    partial file is ever left behind for the next run to mistake
    for a complete model."""
    tmp = dest + ".cut2clip-tmp"
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "Cut2Clip"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            with open(tmp, "wb") as f:
                while True:
                    chunk = resp.read(1024 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    state["downloaded"] += len(chunk)
                    if progress_cb is not None:
                        progress_cb(state["downloaded"], state["total"])
        if (expected_size is not None
                and os.path.getsize(tmp) != expected_size):
            raise RuntimeError(
                f"downloaded {os.path.getsize(tmp)} bytes, "
                f"expected {expected_size}")
        os.replace(tmp, dest)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def ensure_model_downloaded(model: str, progress_cb=None) -> str:
    """Return a local directory holding the faster-whisper *model*
    (``"tiny"``, ``"base"`` …), downloading it first if needed.

    A model already in the faster-whisper/HF cache is returned
    instantly with no network. Otherwise each missing file of
    ``Systran/faster-whisper-{model}`` is downloaded with urllib
    into the HF cache layout, and
    ``progress_cb(downloaded_bytes, total_bytes_or_None)`` reports
    real MB progress as it goes (``total`` is None when the Hub did
    not report file sizes). The returned directory is passed
    straight to WhisperModel, so it never re-downloads. Offline
    with the model cached works; offline without it raises
    RuntimeError with a clear message — it never hangs. A local
    directory passed as *model* is returned as-is."""
    if os.path.isdir(model):
        return model
    if not _MODEL_NAME_RE.match(model or ""):
        raise ValueError(f"Bad Whisper model name {model!r}")
    cached = _find_cached_model(model)
    if cached is not None:
        return cached
    repo_id = _WHISPER_REPO_TEMPLATE.format(model=model)
    files = _repo_files(model)
    sizes = [size for _name, size in files]
    total = sum(sizes) if all(size is not None for size in sizes) else None
    dest_dir = os.path.join(
        _hub_cache_dir(), "models--Systran--faster-whisper-" + model,
        "snapshots", _WHISPER_LOCAL_SNAPSHOT)
    os.makedirs(dest_dir, exist_ok=True)
    state = {"downloaded": 0, "total": total}
    if progress_cb is not None:
        progress_cb(0, total)
    for name, size in files:
        dest = os.path.join(dest_dir, name)
        if (size is not None and os.path.isfile(dest)
                and os.path.getsize(dest) == size):
            # Already downloaded by an earlier (interrupted) run:
            # count it and skip the re-download.
            state["downloaded"] += size
            if progress_cb is not None:
                progress_cb(state["downloaded"], total)
            continue
        url = ("https://huggingface.co/" + repo_id + "/resolve/main/"
               + urllib.parse.quote(name))
        try:
            _download_file(url, dest, size, progress_cb, state)
        except Exception as exc:
            raise RuntimeError(_MODEL_DOWNLOAD_ERROR.format(
                model=model, reason=str(exc))) from exc
    if not _snapshot_is_complete(dest_dir):
        raise RuntimeError(_MODEL_DOWNLOAD_ERROR.format(
            model=model,
            reason="the download finished but model files are missing"))
    return dest_dir

# TikTok palette: pink, yellow, cyan, green.
_TIKTOK_PALETTE = ("&H00A85CFF&", "&H000AD6FF&",
                   "&H00FFE500&", "&H006BFF7C&")
_KARAOKE_DIM = "&H00999999&"       # dim grey for words not yet sung
_NEON_CURRENT = "&H00FF00FF&"     # magenta current word
_NEON_OUTLINE = "&H00FFFF00&"     # cyan outline glow

# Per-style ASS Style line values: fontsize, primary, secondary,
# outline colour, outline width, shadow.
_STYLE_DEFS = {
    "hormozi": (64, "&H00FFFFFF&", "&H0000FFFF&", "&H00000000&", 4, 0),
    "mrbeast": (76, "&H00FFFFFF&", "&H0066FF00&", "&H00000000&", 7, 2),
    "tiktok": (68, "&H00FFFFFF&", "&H0000FFFF&", "&H00000000&", 5, 0),
    "karaoke": (64, "&H00999999&", "&H00FFFFFF&", "&H00000000&", 6, 2),
    "neon": (66, "&H00FFFFFF&", "&H00FF00FF&", "&H00FFFF00&", 8, 2),
    "minimal": (52, "&H00FFFFFF&", "&H00FFFFFF&", "&H00000000&", 2, 1),
    "bangla": (62, "&H00FFFFFF&", "&H0000FFFF&", "&H00000000&", 5, 1),
    "outline_pop": (68, "&H00FFFFFF&", "&H00B84DFF&", "&H00FFFFFF&", 9, 2),
    "gradient": (66, "&H00FFFFFF&", "&H0000FFFF&", "&H00000000&", 5, 1),
}
_STYLE_FONTS = {"bangla": "Nirmala UI"}
# Gradient solid fallback ramp (pink -> orange -> yellow), ASS BGR.
_GRADIENT_RAMP = ("&H00B84DFF&", "&H003D8BFF&", "&H0000C2FF&",
                  "&H0000FFFF&")

_ASS_HEADER_TEMPLATE = """[Script Info]
ScriptType: v4.00+
PlayResX: {play_x}
PlayResY: {play_y}
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{fontname},{fontsize},{primary},{secondary},{outline},&H00000000,-1,0,0,0,100,100,0,0,1,{border},{shadow},2,60,60,{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _ass_header(style: str,
                play_res: tuple[int, int] = (1080, 1920),
                custom_style=None) -> str:
    """The ASS header for *style* (its Style line differs per style).

    ``play_res`` is the output (width, height): captions sit at the
    same relative height whatever the aspect, so MarginV scales
    with the frame height (260 on a 1920-tall frame). For style
    "custom" the values come from ``custom_style`` (a dict or a
    CustomCaptionStyle)."""
    if style == "custom":
        custom = _normalise_custom(custom_style)
        fontname = custom.font
        fontsize, primary, secondary = (custom.size,
                                        hex_to_ass(custom.primary),
                                        hex_to_ass(custom.highlight))
        outline, border, shadow = (hex_to_ass(custom.outline),
                                   custom.outline_width, custom.shadow)
    else:
        fontname = _STYLE_FONTS.get(style, "Arial")
        fontsize, primary, secondary, outline, border, shadow = \
            _STYLE_DEFS[style]
    margin_v = max(40, int(round(260 * play_res[1] / 1920)))
    return _ASS_HEADER_TEMPLATE.format(
        play_x=play_res[0], play_y=play_res[1],
        fontname=fontname,
        fontsize=fontsize, primary=primary, secondary=secondary,
        outline=outline, border=border, shadow=shadow,
        margin_v=margin_v)


ASS_HEADER = _ass_header("hormozi")

WORDS_PER_LINE = 3


def _ass_time(seconds: float) -> str:
    """Seconds to ASS time H:MM:SS.cc."""
    # Integer centiseconds: formatting seconds % 60 with %05.2f turned
    # 59.996 into the invalid "60.00".
    total = int(round(max(0.0, seconds) * 100))
    h, rest = divmod(total, 360000)
    m, rest = divmod(rest, 6000)
    s, cs = divmod(rest, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _line_text(group: list[tuple[float, float, str]], current: int,
               style: str = "hormozi", start_index: int = 0,
               custom_style=None) -> str:
    """The line's words with the ``current`` one highlighted, per
    style. ASS colours are &HBBGGRR&: yellow is &H00FFFF&.
    ``start_index`` is the group's first word in the whole caption,
    so the TikTok palette keeps cycling across line breaks instead
    of restarting on every line."""
    if style == "custom":
        # Like Hormozi (current word in the highlight colour, the
        # rest in the primary colour) but with the user's colours.
        custom = _normalise_custom(custom_style)
        highlight = hex_to_ass(custom.highlight)
        primary = hex_to_ass(custom.primary)
        parts = []
        for j, (_s, _e, word) in enumerate(group):
            if j == current:
                parts.append("{\\c%s}%s{\\c%s}" % (highlight, word, primary))
            else:
                parts.append(word)
        return " ".join(parts)
    if style == "tiktok":
        # Every word wears a palette colour; the current word pops
        # bigger (\fs78 vs the style's 68) and resets afterwards.
        parts = []
        for j, (_s, _e, word) in enumerate(group):
            colour = _TIKTOK_PALETTE[
                (start_index + j) % len(_TIKTOK_PALETTE)]
            if j == current:
                parts.append("{\\fs78\\c%s}%s{\\c&HFFFFFF&\\fs68}"
                             % (colour, word))
            else:
                parts.append("{\\c%s}%s{\\c&HFFFFFF&}" % (colour, word))
        return " ".join(parts)
    if style == "karaoke":
        # Un-sung words stay the style's dim grey; the current word
        # is bright white and pops bigger, then resets to dim grey.
        parts = []
        for j, (_s, _e, word) in enumerate(group):
            if j == current:
                parts.append("{\\c&H00FFFFFF&\\fs76}%s{\\c%s\\fs64}"
                             % (word, _KARAOKE_DIM))
            else:
                parts.append(word)
        return " ".join(parts)
    if style == "neon":
        # White words with the cyan outline glow from the style;
        # the current word turns magenta.
        parts = []
        for j, (_s, _e, word) in enumerate(group):
            if j == current:
                parts.append("{\\c%s}%s{\\c&HFFFFFF&}"
                             % (_NEON_CURRENT, word))
            else:
                parts.append(word)
        return " ".join(parts)
    if style == "mrbeast":
        parts = []
        for j, (_s, _e, word) in enumerate(group):
            if j == current:
                parts.append("{\\fs88\\c&H0066FF00&}%s{\\c&HFFFFFF&\\fs76}" % word)
            else:
                parts.append(word)
        return " ".join(parts)
    if style == "minimal":
        return " ".join(word for _s, _e, word in group)
    if style == "outline_pop":
        parts = []
        for j, (_s, _e, word) in enumerate(group):
            if j == current:
                parts.append("{\\fs80\\c&H00B84DFF&}%s{\\c&HFFFFFF&\\fs68}" % word)
            else:
                parts.append(word)
        return " ".join(parts)
    if style == "gradient":
        parts = []
        for j, (_s, _e, word) in enumerate(group):
            colour = _GRADIENT_RAMP[(start_index + j) % len(_GRADIENT_RAMP)]
            if j == current:
                parts.append("{\\fs78\\c%s}%s{\\c&HFFFFFF&\\fs66}" % (colour, word))
            else:
                parts.append("{\\c%s}%s{\\c&HFFFFFF&}" % (colour, word))
        return " ".join(parts)
    # hormozi / bangla: current word yellow, rest white.

    parts = []
    for j, (_s, _e, word) in enumerate(group):
        if j == current:
            parts.append("{\\c&H00FFFF&}%s{\\c&HFFFFFF&}" % word)
        else:
            parts.append(word)
    return " ".join(parts)


def _clean_words(words: list[tuple[float, float, str]]
                 ) -> list[tuple[float, float, str]]:
    """Make Whisper words safe for ASS.

    ``{``, ``}`` and ``\\`` start override tags in ASS, so they are
    replaced. A word that runs past the next word's start is trimmed
    to it: overlapping events make libass stack two caption lines for
    a few frames, which shows up as flicker.
    """
    cleaned = []
    for start, end, word in words:
        word = (word.replace("\\", "").replace("{", "(").replace("}", ")")
                .replace("\n", " ").strip())
        if word:
            cleaned.append((start, end, word))
    for k in range(len(cleaned) - 1):
        start, end, word = cleaned[k]
        next_start = cleaned[k + 1][0]
        if next_start < end:
            cleaned[k] = (start, max(start + 0.01, next_start), word)
    return cleaned


def words_to_ass(words: list[tuple[float, float, str]], out_path: str,
                 style: str = "hormozi",
                 play_res: tuple[int, int] = (1080, 1920),
                 custom_style=None) -> str:
    """Write an ASS file from (start, end, word) tuples. Words are
    grouped into lines of at most three; each word gets its own
    event, shown for exactly that word's timespan, highlighted
    according to ``style`` (one of CAPTION_STYLES, or "custom" with
    ``custom_style`` — a dict or CustomCaptionStyle of font, size,
    colours, outline and blur). ``play_res`` is the output frame
    size, so the caption layout matches the clip's aspect
    (vertical/square/landscape). A custom blur prefixes every
    Dialogue line with ``{\\blurN}`` (ASS's own glow)."""
    if style not in CAPTION_STYLES and style != "custom":
        raise ValueError(
            f"Unknown caption style {style!r}; "
            f"choose one of {', '.join(CAPTION_STYLES)} or 'custom'")
    words = _clean_words(words)
    blur = 0.0
    if style == "custom":
        blur = _normalise_custom(custom_style).blur
    blur_prefix = f"{{\\blur{blur:g}}}" if blur > 0 else ""
    lines = [_ass_header(style, play_res, custom_style)]
    for i in range(0, len(words), WORDS_PER_LINE):
        group = words[i:i + WORDS_PER_LINE]
        for j, (start, end, _word) in enumerate(group):
            lines.append(
                f"Dialogue: 0,{_ass_time(start)},{_ass_time(end)},"
                f"Default,,0,0,0,,{blur_prefix}"
                f"{_line_text(group, j, style, start_index=i, custom_style=custom_style)}\n")
    with open(out_path, "w", encoding="utf-8") as f:
        f.writelines(lines)
    return out_path


def transcribe_words(path: str, model: str = "tiny",
                     device: str = "auto",
                     cpu_threads: int = 0,
                     language: str | None = None,
                     model_progress_cb=None
                     ) -> list[tuple[float, float, str]]:
    """Transcribe with a cached faster-whisper model and low-latency decoding.

    The model is loaded once and reused for subsequent clips. CPU inference
    uses int8; CUDA uses float16. Greedy decoding reduces work on short
    social clips while retaining word timestamps. (VAD was tried and
    removed: faster-whisper's VAD drops sung vocals on real song audio,
    returning zero words.) ``language`` is a faster-whisper language
    code (``"en"``, ``"bn"`` …); None keeps auto-detection.
    ``model_progress_cb`` (optional) gets
    ``(downloaded_bytes, total_bytes_or_None)`` while the model is
    being downloaded on the first run; a cached model reports
    nothing, so the callback only fires when a download happens."""
    global _WHISPER_CACHE_KEY, _WHISPER_CACHE_MODEL, _LAST_RESOLVED_DEVICE
    from faster_whisper import WhisperModel

    if device == "auto":
        try:
            import ctranslate2
            device = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
        except Exception:
            device = "cpu"
    compute_type = "float16" if device == "cuda" else "int8"
    # Record what this call actually resolved to (see
    # last_resolved_device): the GUI reads it after a run finishes.
    _LAST_RESOLVED_DEVICE = {"device": device,
                             "compute_type": compute_type}
    cache_key = (model, device, compute_type, int(cpu_threads), language)
    with _WHISPER_CACHE_LOCK:
        if _WHISPER_CACHE_KEY != cache_key or _WHISPER_CACHE_MODEL is None:
            model_path = ensure_model_downloaded(
                model, progress_cb=model_progress_cb)
            _WHISPER_CACHE_MODEL = WhisperModel(
                model_path, device=device, compute_type=compute_type,
                cpu_threads=max(0, int(cpu_threads)))
            _WHISPER_CACHE_KEY = cache_key
        whisper = _WHISPER_CACHE_MODEL

    segments, _info = whisper.transcribe(
        path, word_timestamps=True, beam_size=1, language=language)
    words: list[tuple[float, float, str]] = []
    for segment in segments:
        for word in segment.words or []:
            text = word.word.strip()
            if text:
                words.append((word.start, word.end, text))
    return words


def extract_audio(video_path: str, out_path: str | None = None) -> str:
    """Extract the audio of *video_path* to a 16 kHz mono WAV."""
    out_path = out_path or os.path.join(tempfile.gettempdir(),
                                        "shorts-audio.wav")
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", video_path,
           "-vn", "-ac", "1", "-ar", "16000", out_path]
    result = run_ffmpeg(cmd, timeout=ffmpeg_timeout(),
                          label="ffmpeg audio extract")
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg audio extract failed: {result.stderr[-300:]}")
    return out_path


def filter_path(path: str) -> str:
    """Quote and escape a file path for an ffmpeg filter argument.

    ffmpeg parses filter text twice, and ':' separates filter options,
    so an unquoted Windows path like C:\\Users\\me\\a.ass breaks the
    filter. Inside single quotes the path survives the first parse and
    only ':' needs a backslash for the second one: 'C\\:/Users/me/a.ass'.
    """
    s = str(path).replace("\\", "/").replace(":", "\\:")
    s = s.replace("'", "'\\''")
    return "'" + s + "'"


def burn_captions(video_path: str, ass_path: str, output_path: str,
                  performance_mode: str = "auto", progress_cb=None,
                  music_path: str | None = None,
                  music_volume: float = 0.25,
                  music_has_voice: bool = True,
                  video_filters: str | None = None,
                  cancel_cb=None) -> str:
    """Burn ASS subtitles with the selected, hardware-aware encoder profile.

    ``progress_cb`` (optional) gets 0.0 at start and 1.0 when the
    single ffmpeg pass finishes; the burn is one opaque ffmpeg run,
    so there is no finer-grained progress to report. ``music_path``
    (optional) mixes a music track under the voice in the same pass.
    ``video_filters`` (optional) is an effects ``-vf`` fragment (see
    effects.video_filter) applied before the caption burn, so the
    caption-only path keeps the chosen effects in the same encode.
    ``cancel_cb`` (optional) is polled during the encode; raising
    from it stops ffmpeg.
    """
    from .performance import ffmpeg_video_args
    if progress_cb is not None:
        progress_cb(0.0)
    if music_path:
        from .effects import music_audio_chain
        vf = (f"{video_filters}," if video_filters else "")
        graph = (f"[0:v]{vf}ass={filter_path(ass_path)}[v];"
                 + music_audio_chain(music_volume, music_has_voice,
                                     voice="[0:a]", music="[1:a]"))
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", video_path,
               "-stream_loop", "-1", "-i", music_path,
               "-filter_complex", graph,
               "-map", "[v]", "-map", "[aout]",
               *ffmpeg_video_args(performance_mode),
               "-c:a", "aac", "-shortest", "-movflags", "+faststart",
               output_path]
    else:
        vf = (f"{video_filters}," if video_filters else "")
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", video_path,
               "-vf", f"{vf}ass={filter_path(ass_path)}",
               *ffmpeg_video_args(performance_mode),
               "-c:a", "copy", "-movflags", "+faststart", output_path]
    result = run_ffmpeg(cmd, timeout=ffmpeg_timeout(),
                          label="ffmpeg caption burn", cancel_cb=cancel_cb)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg caption burn failed: {result.stderr[-300:]}")
    if progress_cb is not None:
        progress_cb(1.0)
    return output_path
