"""Custom caption style: hex colours, ASS generation, and the
four presets staying exactly as they were."""

import pytest

from src.captions import (CAPTION_STYLES, CustomCaptionStyle,
                          _ass_header, _normalise_custom, ass_to_hex,
                          hex_to_ass, words_to_ass)

WORDS = [(0.0, 0.4, "hello"), (0.4, 0.8, "world"),
         (0.8, 1.2, "again")]


def test_hex_to_ass_and_back():
    assert hex_to_ass("#FF0000") == "&H000000FF&"   # red: BGR order
    assert hex_to_ass("00ff00") == "&H0000FF00&"
    assert hex_to_ass("#FFFFFF") == "&H00FFFFFF&"
    assert ass_to_hex("&H000000FF&") == "#FF0000"
    assert ass_to_hex("&H00FFFF00&") == "#00FFFF"
    with pytest.raises(ValueError):
        hex_to_ass("not-a-colour")
    with pytest.raises(ValueError):
        hex_to_ass("#FFF")
    with pytest.raises(ValueError):
        ass_to_hex("garbage")


def test_normalise_custom_defaults():
    custom = _normalise_custom(None)
    assert custom.font == "Arial"
    assert custom.size == 64
    assert custom.primary == "#FFFFFF"
    assert custom.highlight == "#FFFF00"
    assert custom.blur == 0.0


def test_normalise_custom_dict_and_dataclass():
    custom = _normalise_custom({
        "font": "Verdana", "size": 72, "primary": "#00ff00",
        "highlight": "#ff00ff", "outline": "#111111",
        "outline_width": 6, "shadow": 1, "blur": 2.5})
    assert custom.font == "Verdana"
    assert custom.size == 72
    assert custom.primary == "#00FF00"  # normalised to upper #RRGGBB
    assert custom.highlight == "#FF00FF"
    assert custom.outline_width == 6
    assert custom.blur == 2.5
    same = _normalise_custom(CustomCaptionStyle(font="Tahoma", size=50))
    assert same.font == "Tahoma" and same.size == 50
    with pytest.raises(ValueError):
        _normalise_custom({"primary": "red"})
    with pytest.raises(ValueError):
        _normalise_custom(42)


def test_normalise_custom_sanitises_font_and_clamps():
    custom = _normalise_custom({
        "font": "Bad,Font{Name}", "size": 500,
        "outline_width": 99, "blur": 99})
    assert custom.font == "BadFontName"  # commas/braces break ASS
    assert custom.size == 200
    assert custom.outline_width == 20
    assert custom.blur == 10.0


def test_custom_header_uses_custom_values(tmp_path):
    out = tmp_path / "c.ass"
    words_to_ass(WORDS, str(out), style="custom", custom_style={
        "font": "Verdana", "size": 72, "primary": "#00FF00",
        "highlight": "#FF00FF", "outline": "#111111",
        "outline_width": 6, "blur": 2})
    text = out.read_text(encoding="utf-8")
    header = [line for line in text.splitlines()
              if line.startswith("Style:")][0]
    assert "Verdana,72,&H0000FF00&,&H00FF00FF&,&H00111111&" in header
    assert ",6,0," in header  # outline width 6, shadow 0


def test_custom_lines_highlight_and_blur(tmp_path):
    out = tmp_path / "c.ass"
    words_to_ass(WORDS, str(out), style="custom", custom_style={
        "primary": "#00FF00", "highlight": "#FF00FF", "blur": 2})
    dialogues = [line for line in out.read_text(encoding="utf-8")
                 .splitlines() if line.startswith("Dialogue:")]
    assert len(dialogues) == 3
    # Every line carries the ASS blur glow prefix.
    assert all("{\\blur2}" in line for line in dialogues)
    # The current word wears the highlight colour, then resets to
    # the primary colour.
    assert "{\\c&H00FF00FF&}hello{\\c&H0000FF00&}" in dialogues[0]
    assert "{\\c&H00FF00FF&}world{\\c&H0000FF00&}" in dialogues[1]


def test_custom_without_blur_has_no_blur_override(tmp_path):
    out = tmp_path / "c.ass"
    words_to_ass(WORDS, str(out), style="custom")
    text = out.read_text(encoding="utf-8")
    assert "\\blur" not in text
    # Defaults are the Hormozi look (Arial 64, white/yellow).
    assert "Style: Default,Arial,64,&H00FFFFFF&,&H0000FFFF&" in text


def test_custom_header_direct(tmp_path):
    header = _ass_header("custom", (1080, 1920),
                         {"font": "Tahoma", "size": 80})
    assert "Style: Default,Tahoma,80," in header


def test_presets_unchanged(tmp_path):
    """Presets use Arial, except Bangla bold's Bangla-capable font."""
    for style in CAPTION_STYLES:
        out = tmp_path / f"{style}.ass"
        words_to_ass(WORDS, str(out), style=style)
        header = [line for line in out.read_text(encoding="utf-8")
                  .splitlines() if line.startswith("Style:")][0]
        assert ("Nirmala UI," if style == "bangla" else "Arial,") in header
        assert "\\blur" not in out.read_text(encoding="utf-8")


def test_unknown_style_still_rejected(tmp_path):
    with pytest.raises(ValueError):
        words_to_ass(WORDS, str(tmp_path / "x.ass"), style="fancy")
