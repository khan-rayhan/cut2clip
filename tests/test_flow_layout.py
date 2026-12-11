"""The main window has a left sidebar (Make Clips, Live Monitor,
Settings — horizontal labels, listed vertically) switching a
QStackedWidget; the flow page is one scrollable page with four
numbered sections in order (Source, Style, Review, Finished
clips), and all settings-related options live on their own
Settings page. Runs offscreen.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

PySide6 = pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication, QListWidget, QStackedWidget  # noqa: E402

from src.gui.main_window import MainWindow  # noqa: E402
from src.ingestion import VideoInfo  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _window():
    return MainWindow(settings_org="ShortsAppTest",
                      settings_app="TestFlow")


def _is_on_page(window, widget, page):
    """True when ``widget`` sits somewhere inside ``page``."""
    parent = widget
    while parent is not None:
        if parent is page:
            return True
        parent = parent.parentWidget()
    return False


def test_sidebar_is_vertical_with_horizontal_labels(app):
    """Navigation is a QListWidget on the left, not rotated tabs:
    three items listed vertically, each label reading horizontally."""
    window = _window()
    assert isinstance(window.nav_list, QListWidget)
    assert window.nav_list.count() == 3
    assert [window.nav_list.item(i).text() for i in range(3)] == [
        "Make Clips", "Live Monitor", "Settings"]
    assert isinstance(window.pages, QStackedWidget)
    assert window.pages.count() == 3
    window.close()


def test_page_order(app):
    window = _window()
    assert window.pages.widget(0) is window.vod_tab
    assert window.pages.widget(1) is window.live_tab
    assert window.pages.widget(2) is window.settings_tab
    assert window.pages.currentIndex() == 0
    assert window.nav_list.currentRow() == 0
    window.close()


def test_sidebar_click_switches_page(app):
    window = _window()
    window.nav_list.setCurrentRow(2)
    assert window.pages.currentIndex() == 2
    window.nav_list.setCurrentRow(0)
    assert window.pages.currentIndex() == 0
    window.close()


def test_flow_sections_in_order(app):
    window = _window()
    titles = [title.text() for _panel, title in window._flow_sections]
    assert titles == [
        "1 — Source",
        "2 — Style",
        "3 — Review",
        "4 — Finished clips",
    ]
    # Every section is a glass panel with the same objectName.
    for panel, _title in window._flow_sections:
        assert panel.objectName() == "panel"
    window.close()


def test_flow_page_is_scrollable(app):
    window = _window()
    scroll = window._scroll
    assert scroll.widgetResizable()
    # The page is taller than the window, so it scrolls: the
    # content's preferred height exceeds the window height.
    assert scroll.widget().sizeHint().height() > window.height()
    window.close()


def test_live_monitor_is_second_page(app):
    window = _window()
    assert window.pages.widget(1) is window.live_tab
    # The live controls still live on the second page.
    assert window.live_button is not None
    assert window.z_spin is not None
    assert not window.live_button.isEnabled()
    window.close()


def test_live_detection_switches_to_live_page(app):
    window = _window()
    info = VideoInfo(url="https://example.invalid/live", title="Live",
                     duration=None, is_live=True, heatmap=[],
                     auto_caption_urls={})
    window._on_detected(info)
    assert window.pages.currentIndex() == 1
    assert window.nav_list.currentRow() == 1
    assert window.live_button.isEnabled()
    window.close()


def test_all_controls_still_present(app):
    """Every control the old layout had still exists on the window,
    split between the flow page and the Settings tab."""
    window = _window()
    for name in (
        "url_edit", "detect_button", "upload_button", "info_label",
        "out_edit", "save_to_button", "model_combo", "performance_combo",
        "device_combo", "aspect_combo", "language_combo", "caption_combo",
        "effects_combo", "music_edit", "music_volume_spin",
        "windows_list", "process_button", "auto_button", "vod_progress",
        "preview", "offset_slider", "zoom_slider", "reframe_button",
        "outputs_list", "ytdlp_label", "ytdlp_check_button",
        "ytdlp_update_button", "app_version_label", "app_check_button",
    ):
        assert getattr(window, name, None) is not None, name
    window.close()


def test_settings_controls_live_on_the_settings_page(app):
    """Settings-related options moved out of the flow page into
    their own page; flow controls stay on the Make Clips page."""
    window = _window()
    settings_tab = window.settings_tab
    for name in (
        "out_edit", "save_to_button", "model_combo", "performance_combo",
        "device_combo", "aspect_combo", "language_combo",
        "ytdlp_label", "ytdlp_check_button", "ytdlp_update_button",
        "app_version_label", "app_check_button",
    ):
        assert _is_on_page(window, getattr(window, name), settings_tab), name
    flow_tab = window.vod_tab
    for name in (
        "url_edit", "detect_button", "upload_button", "info_label",
        "caption_combo", "effects_combo", "music_edit",
        "music_volume_spin", "windows_list", "process_button",
        "auto_button", "vod_progress", "preview", "offset_slider",
        "zoom_slider", "reframe_button", "outputs_list",
    ):
        assert _is_on_page(window, getattr(window, name), flow_tab), name
    window.close()
