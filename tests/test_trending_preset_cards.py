"""Trending caption styles + effects as visual selectable cards."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
from src.captions import CAPTION_STYLES, words_to_ass
from src.effects import EFFECT_PRESETS, video_filter

TRENDING = ("hormozi", "mrbeast", "karaoke", "neon", "minimal",
            "bangla", "outline_pop", "gradient")
NEW_EFFECTS = ("zoom_punch", "shake", "flash", "blur_bg")


def test_trending_caption_styles_exist(tmp_path):
    for style in TRENDING:
        assert style in CAPTION_STYLES
        out = tmp_path / f"{style}.ass"
        words_to_ass([(0.0, 0.5, "THIS"), (0.5, 1.0, "IS"),
                      (1.0, 1.5, "HUGE")], str(out), style=style)
        text = out.read_text(encoding="utf-8")
        assert "Dialogue:" in text and "HUGE" in text


def test_bangla_style_uses_bangla_capable_font(tmp_path):
    out = tmp_path / "bn.ass"
    words_to_ass([(0.0, 0.5, "বাংলা")], str(out), style="bangla")
    assert "Nirmala UI" in out.read_text(encoding="utf-8")


def test_gradient_is_solid_per_word_fallback(tmp_path):
    out = tmp_path / "g.ass"
    words_to_ass([(0.0, 0.5, "ONE"), (0.5, 1.0, "TWO"),
                  (1.0, 1.5, "THREE")], str(out), style="gradient")
    text = out.read_text(encoding="utf-8")
    # different solid colours per word, no fake gradient claim
    assert text.count("\\c&H") >= 3


def test_new_effect_presets_have_filters():
    for name in NEW_EFFECTS:
        assert name in EFFECT_PRESETS
        assert video_filter(name, 1080, 1920)


@pytest.fixture(scope="module")
def app():
    PySide6 = pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_caption_cards_click_selects_style(app):
    from src.gui.main_window import MainWindow
    w = MainWindow(settings_org="ShortsAppTest", settings_app="TestCards")
    assert set(TRENDING) <= set(w.caption_card_buttons)
    w.caption_card_buttons["mrbeast"].click()
    assert w.caption_combo.currentData() == "mrbeast"
    assert w.caption_card_buttons["mrbeast"].isChecked()
    assert not w.caption_card_buttons["hormozi"].isChecked()
    # combo change syncs back to cards
    w._set_combo(w.caption_combo, "bangla")
    assert w.caption_card_buttons["bangla"].isChecked()
    w.close()


def test_effect_cards_click_selects_preset(app):
    from src.gui.main_window import MainWindow
    w = MainWindow(settings_org="ShortsAppTest", settings_app="TestCards")
    assert set(NEW_EFFECTS) <= set(w.effects_card_buttons)
    w.effects_card_buttons["zoom_punch"].click()
    assert w.effects_combo.currentData() == "zoom_punch"
    assert w.effects_card_buttons["zoom_punch"].isChecked()
    w._set_combo(w.effects_combo, "blur_bg")
    assert w.effects_card_buttons["blur_bg"].isChecked()
    w.close()
