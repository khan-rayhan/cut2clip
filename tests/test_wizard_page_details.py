"""Per-page details/actions: every wizard page explains itself."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
PySide6 = pytest.importorskip("PySide6")
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QListWidgetItem  # noqa: E402
from src.gui.main_window import MainWindow  # noqa: E402

@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])

def _window():
    return MainWindow(settings_org="ShortsAppTest", settings_app="TestPageDetails")

def test_source_paste_clear_and_summary(app):
    w = _window()
    QApplication.clipboard().setText(" https://youtube.com/watch?v=x ")
    w.paste_source_button.click()
    assert w.url_edit.text() == "https://youtube.com/watch?v=x"
    assert "youtube.com" in w.source_detail_label.text()
    assert "40s" in w.source_detail_label.text()
    w.clear_source_button.click()
    assert w.url_edit.text() == ""
    assert "No source" in w.source_detail_label.text()
    w.close()

def test_detect_selection_actions_and_summary(app):
    w = _window()
    for i in range(4):
        item = QListWidgetItem(f"clip {i}")
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(Qt.CheckState.Checked)
        w.windows_list.addItem(item)
    w._refresh_page_details()
    assert "4 of 4 selected" in w.detect_summary_label.text()
    w.select_none_button.click()
    assert "0 of 4 selected" in w.detect_summary_label.text()
    assert not w.process_button.isEnabled()
    w.select_top3_button.click()
    assert [w.windows_list.item(i).checkState() == Qt.CheckState.Checked
            for i in range(4)] == [True, True, True, False]
    assert w.process_button.isEnabled()
    w.select_all_button.click()
    assert "4 of 4 selected" in w.detect_summary_label.text()
    w.close()

def test_frame_caption_effects_export_summaries(app):
    w = _window()
    w.offset_slider.setValue(25)
    w.zoom_slider.setValue(150)
    w._refresh_page_details()
    assert "Shift +25%" in w.frame_summary_label.text()
    assert "Zoom 150%" in w.frame_summary_label.text()
    w.reset_framing_button.click()
    assert (w.offset_slider.value(), w.zoom_slider.value()) == (0, 100)
    w._set_combo(w.caption_combo, "neon")
    w._refresh_page_details()
    assert "Neon glow" in w.caption_detail_label.text()
    assert "THIS IS HUGE" in w.caption_preview_label.text()
    w._set_combo(w.effects_combo, "zoom_punch")
    w.music_edit.setText("/tmp/track.mp3")
    w._refresh_page_details()
    assert "Zoom punch" in w.effects_detail_label.text()
    assert "track.mp3" in w.effects_detail_label.text()
    assert "Neon glow" in w.export_summary_label.text()
    assert "Zoom punch" in w.export_summary_label.text()
    assert w.open_output_folder_button.text() == "Open output folder"
    w.close()

def test_live_presets_clear_log_and_settings_reset(app):
    w = _window()
    w.live_preset_buttons["high"].click()
    assert w.z_spin.value() == 3.5
    assert "High" in w.live_detail_label.text()
    w.live_log.appendPlainText("hello")
    w.clear_live_log_button.click()
    assert w.live_log.toPlainText() == ""
    w.duration_spin.setValue(90)
    w._set_combo(w.caption_combo, "neon")
    w.reset_defaults_button.click()
    assert w.duration_spin.value() == 40
    assert w.caption_combo.currentData() == "hormozi"
    assert w.z_spin.value() == 2.5
    w.close()

def test_live_summary_counts_live_clips_not_finished(app):
    w = _window()
    w.outputs_list.addItem("finished.mp4")
    w.live_clips.addItem("live1.mp4")
    w.live_clips.addItem("live2.mp4")
    # rowsInserted refreshes the summary without a manual refresh.
    assert "2 live clips" in w.live_detail_label.text()
    assert "finished clips" not in w.live_detail_label.text()
    w.live_clips.takeItem(0)
    assert "1 live clips" in w.live_detail_label.text()
    w.close()

def test_effects_before_after_preview_updates(app):
    w = _window()
    assert not w.effect_before_label.pixmap().isNull()
    assert not w.effect_after_label.pixmap().isNull()
    before = w.effect_after_label.pixmap().toImage()
    w._set_combo(w.effects_combo, "zoom_punch")
    w._refresh_page_details()
    after = w.effect_after_label.pixmap().toImage()
    assert before != after
    assert "Zoom punch" in w.effect_after_caption.text()
    w.close()
