"""The Claymorphism theme applies and the main window renders with it.

Runs offscreen, so it works on CI runners with no display too.
"""

import os
import re

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

PySide6 = pytest.importorskip("PySide6")
from PySide6.QtGui import QFontDatabase, QFontInfo  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from src.gui.theme import STYLE, apply_theme  # noqa: E402


def _app():
    app = QApplication.instance()
    return app or QApplication([])


def test_theme_stylesheet_is_classic():
    """The Claymorphism theme (final, 2026-12-13): puffy pastel
    panels with thick white borders and 26px corners on a warm
    cream page, translucent glass pastels over ambient glow,
    darkened pink primary."""
    app = _app()
    apply_theme(app)
    sheet = app.styleSheet()
    assert "qlineargradient" not in sheet
    assert "#FFF3E8" in sheet  # cream page
    for pastel in ("rgba(253, 227, 222, 0.52)",
                   "rgba(220, 239, 247, 0.52)",
                   "rgba(226, 247, 226, 0.52)",
                   "rgba(237, 233, 250, 0.52)"):
        assert pastel in sheet
    assert "border: 3px solid rgba(255, 255, 255, 0.92)" in sheet
    assert "border-radius: 26px" in sheet
    assert "QPushButton#primary" in sheet
    assert "#C22E63" in sheet  # darkened pink, 5.43:1 on white
    assert "QPushButton#accent" in sheet and "QPushButton#danger" in sheet
    assert "QPushButton#secondary" in sheet
    # Visible keyboard focus ring on buttons and lists.
    assert "QPushButton:focus" in sheet
    assert "QListWidget:focus" in sheet
    # White clay inputs with plum text and readable placeholder.
    assert "placeholder-text-color: #6B5585" in sheet
    assert "color: #4A2C6D" in sheet
    assert "QSpinBox::up-button" in sheet
    assert "QComboBox::drop-down" in sheet
    assert "QComboBox::down-arrow" in sheet
    assert "down-arrow.png" in sheet
    assert "QLabel#option" in sheet
    assert "QLabel#section" in sheet
    assert "font-weight: bold" in sheet
    assert 'font-family: "' in sheet
    assert "QLabel#chip" in sheet
    assert "QWidget#panel" in sheet
    assert "QListWidget::indicator" in sheet
    assert "check.png" in sheet
    assert "QSpinBox::up-arrow" in sheet
    assert "QSpinBox::down-arrow" in sheet
    assert "up-arrow.png" in sheet
    assert "QLabel#hero" in sheet
    assert "font-size: 36px" not in sheet
    assert "QLabel#tagline" in sheet
    assert "font-size: 11px" in sheet
    assert "margin-top: -4px" in sheet


def test_theme_uses_installed_single_font_families():
    app = _app()
    apply_theme(app)
    sheet = app.styleSheet()
    families = re.findall(r'font-family:\s*"([^"]+)";', sheet)
    available = set(QFontDatabase.families())
    assert len(families) == 3
    assert all("," not in family for family in families)
    if available:
        assert all(family in available for family in families)
        label = QLabel("Readable preview text")
        label.show()
        app.processEvents()
        # Requested family must be one of the resolved families;
        # QFontInfo may report a substituted alias (e.g. the
        # "Sans Serif" system alias resolving to Noto Sans).
        assert label.font().family() in families


def test_down_arrow_asset_exists():
    from pathlib import Path

    assert (Path(__file__).resolve().parent.parent
            / "src" / "gui" / "down-arrow.png").is_file()


def test_up_arrow_asset_exists():
    from pathlib import Path

    assert (Path(__file__).resolve().parent.parent
            / "src" / "gui" / "up-arrow.png").is_file()


def test_logo_asset_exists():
    from pathlib import Path

    from PIL import Image

    logo = (Path(__file__).resolve().parent.parent
            / "src" / "gui" / "logo.png")
    assert logo.is_file()
    image = Image.open(logo).convert("RGBA")
    # Rounded corners: the four corner pixels are transparent.
    assert image.getpixel((0, 0))[3] == 0
    assert image.getpixel((image.width - 1, 0))[3] == 0
    assert image.getpixel((0, image.height - 1))[3] == 0
    assert image.getpixel((image.width - 1, image.height - 1))[3] == 0
    # Blended with the background: the alpha channel spans fully
    # transparent (dark background) to fully opaque (bright letters).
    assert image.getchannel("A").getextrema() == (0, 255)
    # Sharp edges: few semi-transparent pixels (only the 1px edge).
    import numpy as np

    alpha = np.asarray(image.getchannel("A"))
    mid = ((alpha > 10) & (alpha < 245)).mean()
    assert mid < 0.10
    # No colour filled in the letters' empty spaces (the "p" bowl and
    # the tagline A/R/D counters): only the thin letter-outline rims
    # may still match the navy background, never a filled blob.
    arr = np.asarray(image).astype(np.float32)
    navy = np.array([13.0, 22.0, 35.0])
    dist = np.sqrt(((arr[..., :3] - navy) ** 2).sum(axis=2))
    assert int(((arr[..., 3] > 128) & (dist < 40)).sum()) < 2500


def test_check_asset_exists():
    from pathlib import Path

    assert (Path(__file__).resolve().parent.parent
            / "src" / "gui" / "check.png").is_file()


def test_dead_background_artwork_is_gone():
    """ECC Minor: the Claymorphism window paints its own cream
    page, so the old background artwork and its loaders were
    dead weight (288 KB shipped in every installer)."""
    from pathlib import Path

    from src.gui import theme

    assert not (Path(__file__).resolve().parent.parent
                / "src" / "gui" / "background.jpg").exists()
    assert not hasattr(theme, "background_pixmap")
    assert not hasattr(theme, "background_blurred_pixmap")


def test_main_window_builds_with_theme(tmp_path):
    from src.gui.main_window import MainWindow
    from src.highlights import ClipWindow

    app = _app()
    apply_theme(app)
    window = MainWindow(settings_org="ShortsAppTest", settings_app="ThemeTest")
    window.show()
    app.processEvents()
    assert window.detect_button.objectName() == "primary"
    assert window.process_button.objectName() == "primary"
    assert window.live_button.objectName() == "accent"
    assert window.info_label.objectName() == "info"
    assert window.tagline_label.objectName() == "tagline"
    assert window.tagline_label.text() == (
        "C R E A T E .  E D I T .  S H A R E .")
    # The hero is the logo image, not a clay panel.
    assert all(w is not window.hero_label for w, _ in window._glass)
    # The header shows the logo (rounded corners baked in), 45px tall.
    from PySide6.QtWidgets import QLabel

    assert isinstance(window.hero_label, QLabel)
    assert window.hero_label.text() == ""
    pixmap = window.hero_label.pixmap()
    assert pixmap is not None and not pixmap.isNull()
    assert pixmap.height() == 45
    # A realistic Pre-Recorded state renders without crashing.
    window._on_windows([
        ClipWindow(start=12.0, end=52.0, peak_time=30.0, score=0.91,
                   source="heatmap"),
        ClipWindow(start=120.0, end=160.0, peak_time=140.0, score=0.74,
                   source="audio"),
    ])
    app.processEvents()
    shot = tmp_path / "window.png"
    assert window.grab().save(str(shot)) and shot.stat().st_size > 0
    window.close()
