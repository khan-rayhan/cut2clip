"""Main window: paste a URL, detect pre-recorded or live, get clips."""

from __future__ import annotations

import os

from PySide6.QtCore import (QEvent, QPoint, QRect, QRectF, QSettings,
                            QStandardPaths, Qt, QTimer, QUrl)
from PySide6.QtGui import (
    QColor, QDesktopServices, QFont, QFontMetrics, QImage, QKeySequence,
    QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
    QRadialGradient, QShortcut)
from PySide6.QtWidgets import (
    QApplication, QAbstractSpinBox, QColorDialog, QComboBox, QFileDialog,
    QFontComboBox, QFrame,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
    QGridLayout, QScrollArea, QSizePolicy, QSlider, QSpinBox,
    QDoubleSpinBox, QStackedWidget, QVBoxLayout, QWidget)

from .. import (__version__, audio_separation, captions, device_info,
                highlights, ingestion, platform_presets, presets,
                thumbnail, updates)
from ..hotkeys import DEFAULT_HOTKEY, HotkeyManager
from ..keyframe_editor import KeyframePoint, TimelineWidget
from ..keyframes import interpolate_framing, upsert_keyframe
from ..manual_frames import ManualFramesEditor
from .preview import ClipPreview
from .theme import logo_pixmap
from .window_chrome import app_icon, apply_dwm_titlebar
from .workers import (AppDownloadWorker, AppUpdateCheckWorker, ClipsWorker,
                      DeviceDetectWorker, LiveWorker, ProbeWorker,
                      TaskWorker, VodClipWorker, YtDlpCheckWorker,
                      YtDlpUpdateWorker)

ORG = "ShortsApp"
APP = "ShortsApp"

# QSettings key remembering which yt-dlp version's update popup
# the user dismissed with "Later", so the silent launch check
# does not pop the same dialog on every launch. A newer yt-dlp
# than the dismissed one pops again; a manual check always does.
_YTDLP_DISMISSED_KEY = "updates/ytdlp_dismissed_version"

# Display text for the bottom option dropdowns: the shown word starts
# with a capital letter, while the stored value stays lowercase so the
# pipeline, settings and saved values never change.
_COMBO_OPTIONS = {
    "model": [("Tiny", "tiny"), ("Base", "base"), ("Small", "small")],
    "performance": [("Auto", "auto"), ("Lite", "lite"),
                    ("Balanced", "balanced"), ("Fast", "fast")],
    "captions": [("Hormozi", "hormozi"), ("MrBeast bold", "mrbeast"),
                 ("TikTok", "tiktok"), ("Karaoke highlight", "karaoke"),
                 ("Neon glow", "neon"), ("Minimal clean", "minimal"),
                 ("Bangla bold", "bangla"),
                 ("Outline pop", "outline_pop"),
                 ("Gradient", "gradient"), ("Custom", "custom")],
    "device": [("Auto", "auto"), ("CPU", "cpu"), ("CUDA", "cuda")],
    # v2: output shape, caption language (None = auto-detect) and
    # the cinematic-effect preset (see effects.EFFECT_PRESETS).
    "aspect": [("Vertical 9:16", "vertical"), ("Square 1:1", "square"),
               ("Landscape 16:9", "landscape")],
    "language": [("Auto", None), ("English", "en"), ("Bangla", "bn"),
                 ("Hindi", "hi"), ("Spanish", "es"), ("French", "fr"),
                 ("German", "de"), ("Portuguese", "pt"), ("Arabic", "ar"),
                 ("Japanese", "ja")],
    "effects": [("None", "none"), ("Zoom punch", "zoom_punch"),
                ("Shake", "shake"), ("Flash", "flash"),
                ("Blur background", "blur_bg"),
                ("Vignette", "vignette"), ("Warm grade", "grade"),
                ("Film grain", "grain"), ("Letterbox", "letterbox"),
                ("Cinematic", "cinematic"), ("Glow", "glow")],
}

# Visual preset cards: (label, value, sample HTML, thumbnail bg).
# The sample is what the style looks like, so picking is by eye.
_CAPTION_CARDS = [
    ("Hormozi", "hormozi",
     'THIS IS <font color="#FFFF00">HUGE</font>', "#241430"),
    ("MrBeast bold", "mrbeast",
     'THIS IS <font color="#00FF66">HUGE!</font>', "#101820"),
    ("Karaoke highlight", "karaoke",
     '<font color="#999999">THIS IS</font> HUGE', "#1C1C28"),
    ("Neon glow", "neon",
     'THIS IS <font color="#FF00FF">HUGE</font>', "#081A2A"),
    ("Minimal clean", "minimal", "This is huge", "#2A2A2A"),
    ("Bangla bold", "bangla",
     'এটা <font color="#FFFF00">দারুণ</font>', "#241430"),
    ("Outline pop", "outline_pop",
     'THIS IS <font color="#FF4DB8">HUGE</font>', "#FFF3E8"),
    ("Gradient", "gradient",
     '<font color="#FF4DB8">THIS</font> '
     '<font color="#FF8B3D">IS</font> '
     '<font color="#FFFF00">HUGE</font>', "#241430"),
    ("TikTok", "tiktok",
     '<font color="#FF5CA8">THIS</font> '
     '<font color="#FFD60A">IS</font> '
     '<font color="#00E5FF">HUGE</font>', "#101820"),
    ("Custom", "custom", "Your style", "#3A2A4A"),
]

_EFFECT_CARDS = [
    ("None", "none", "—", "#EDE7F2"),
    ("Zoom punch", "zoom_punch", "ZOOM!", "#FFD9E8"),
    ("Shake", "shake", "SHAKE", "#FFE3C2"),
    ("Flash", "flash", "FLASH", "#FFF3B0"),
    ("Blur background", "blur_bg", "BLUR BG", "#D9E8FF"),
    ("Cinematic", "cinematic", "CINEMA", "#D8CFF2"),
    ("Glow", "glow", "GLOW", "#FFE0F2"),
    ("Vignette", "vignette", "VIGNETTE", "#E2D9F2"),
    ("Warm grade", "grade", "WARM", "#FFE0CC"),
    ("Film grain", "grain", "GRAIN", "#E8E0D8"),
    ("Letterbox", "letterbox", "▬ ▬", "#D9D9E3"),
]


def _preset_cards(cards, on_pick, columns=5):
    """Grid of checkable visual preset cards. Clicking a card calls
    on_pick(value); returns (widget, {value: button})."""
    widget = QWidget()
    grid = QGridLayout(widget)
    grid.setContentsMargins(0, 4, 0, 4)
    grid.setSpacing(8)
    buttons = {}
    for i, (label, value, sample, bg) in enumerate(cards):
        btn = QPushButton()
        btn.setCheckable(True)
        btn.setFixedHeight(92)
        btn.setAccessibleName(label)
        btn.setToolTip(label)
        btn.setStyleSheet(
            "QPushButton { background: white; border: 2px solid #E8D8E8;"
            " border-radius: 14px; padding: 4px; }"
            "QPushButton:checked { background: #FFE3EE;"
            " border: 3px solid #C22E63; }"
            "QPushButton:hover { border-color: #C22E63; }")
        lay = QVBoxLayout(btn)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(4)
        thumb = QLabel(sample)
        thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        thumb.setWordWrap(True)
        thumb.setFixedHeight(44)
        thumb.setStyleSheet(
            f"background: {bg}; color: {_contrasting_text(bg)};"
            " border-radius: 9px;"
            " font-size: 16px; font-weight: 800; padding: 4px;")
        thumb.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        name = QLabel(label)
        name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        name.setWordWrap(True)
        name.setStyleSheet("color: #4A2C6D; font-weight: 700;")
        name.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        lay.addWidget(thumb)
        lay.addWidget(name)
        btn.clicked.connect(lambda _c=False, v=value: on_pick(v))
        grid.addWidget(btn, i // columns, i % columns)
        buttons[value] = btn
    rows = (len(cards) + columns - 1) // columns
    widget.setMinimumHeight(rows * 92 + (rows - 1) * 8 + 8)
    return widget, buttons


def _sync_cards(buttons, value) -> None:
    for v, btn in buttons.items():
        btn.setChecked(v == value)


def _contrasting_text(hex_colour: str) -> str:
    """White text on dark colours, black text on light ones — for
    the custom-caption colour swatch buttons."""
    try:
        r = int(hex_colour[1:3], 16)
        g = int(hex_colour[3:5], 16)
        b = int(hex_colour[5:7], 16)
    except (ValueError, IndexError):
        return "#111111"
    luminance = 0.299 * r + 0.587 * g + 0.114 * b
    return "white" if luminance < 128 else "#111111"


def _fmt(seconds: float) -> str:
    seconds = max(0, int(seconds))
    h, r = divmod(seconds, 3600)
    m, s = divmod(r, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def _repolish(widget) -> None:
    """Re-apply the style sheet after an objectName change."""
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def _unused_output_path(path: str) -> str:
    """Avoid silently overwriting a clip from an earlier run."""
    if not os.path.exists(path):
        return path
    stem, suffix = os.path.splitext(path)
    index = 2
    while os.path.exists(f"{stem}-{index}{suffix}"):
        index += 1
    return f"{stem}-{index}{suffix}"


class _FontComboBox(QFontComboBox):
    """Font picker for the Custom caption style.

    A plain QFontComboBox is empty when the system font database
    reports no families — that happens under the offscreen
    platform plugin on the Windows CI runner, so the picker had
    nothing to pick and the custom-settings roundtrip test
    failed there (it passes on Linux, where fonts are present).
    When the database is empty this falls back to a fixed list
    of common font names, and currentFont()/setCurrentFont()
    use the picked name verbatim instead of Qt's font matching
    (which would substitute a different installed family and
    break the save/load roundtrip for a name that is not
    actually installed)."""

    FALLBACK_FONTS = ("Arial", "Times New Roman", "Courier New",
                      "Georgia", "Verdana")

    def __init__(self, parent=None):
        super().__init__(parent)
        self._font_fallback = self.count() == 0
        if self._font_fallback:
            self.addItems(list(self.FALLBACK_FONTS))

    def currentFont(self):  # noqa: N802 - Qt naming
        if getattr(self, "_font_fallback", False):
            return QFont(self.currentText())
        return super().currentFont()

    def setCurrentFont(self, font):  # noqa: N802 - Qt naming
        if getattr(self, "_font_fallback", False):
            index = self.findText(font.family())
            if index >= 0:
                self.setCurrentIndex(index)
            return
        super().setCurrentFont(font)


class MainWindow(QMainWindow):
    def __init__(self, settings_org: str = ORG, settings_app: str = APP):
        super().__init__()
        self.setWindowTitle(f"Cut2Clip v{__version__}")
        self.setWindowIcon(app_icon())
        self.resize(880, 900)
        self.setMinimumSize(760, 640)
        self.setAcceptDrops(True)
        self.settings = QSettings(settings_org, settings_app)
        self._workers: list = []
        self._windows: list[highlights.ClipWindow] = []
        self._pending: list[highlights.ClipWindow] = []
        # Finished-clip sources, for the review re-render: output
        # path -> {source, start, end, settings...}. Live clips have
        # no re-cuttable source and record reframe=False.
        self._clip_sources: dict[str, dict] = {}
        self._current_job: dict | None = None
        self._run_out_path: str | None = None  # review re-render target
        self._reframe_offset = 0.0  # review sliders, per re-render
        self._reframe_zoom = 1.0
        # Manual keyframes for the selected clip: (time_s, offset,
        # zoom) points, clip-relative. Empty = framing follows the
        # Shift/Zoom sliders for the whole clip.
        self._keyframes: list = []
        self._run_keyframes: list | None = None
        # Manual video+webcam layout for a re-render (dict from
        # src.manual_frames); None = auto-framing/keyframes.
        self._run_manual_layout: dict | None = None
        # Custom caption colours (hex); the other custom values live
        # on their controls.
        self._custom_primary = "#FFFFFF"
        self._custom_highlight = "#FFFF00"
        self._custom_outline = "#000000"
        self._live_worker: LiveWorker | None = None
        # Update checks: run once, silently, shortly after the window
        # is first shown (never in tests, which never show it).
        self._update_check_started = False
        self._dwm_applied = False
        self._ytdlp_latest: str | None = None
        # VOD batch cancel state.
        self._current_vod_worker = None
        self._cancel_requested = False
        self._cancelled_clips = 0
        # Ctrl+Alt+M toggles live monitoring (in-app shortcut; the
        # manager owns the toggle state, see src/hotkeys.py).
        self._hotkey_manager = HotkeyManager(
            on_toggle=self._on_hotkey_toggle)
        self._hotkey_shortcut = QShortcut(
            QKeySequence("Ctrl+Alt+M"), self)
        self._hotkey_shortcut.activated.connect(
            self._hotkey_manager.trigger)
        self._build_ui()
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        self._load_settings()
        # Device & GPU detection runs on a worker thread (see
        # _start_device_detection): it imports torch and can run
        # nvidia-smi twice, which stalls window construction for
        # seconds on a PC with torch installed. The labels fill
        # in when detection finishes.
        self._device_worker: DeviceDetectWorker | None = None
        self._start_device_detection()
        # Claymorphism panels: (widget, corner radius). The paintEvent
        # draws a soft clay shadow behind each one; the pastel fill
        # and thick white border come from the theme sheet. The flow page is one scrollable page
        # of numbered sections; hidden tab pages are skipped.
        self._glass = [
            (self.info_label, 18),
            (self.nav_list, 26),
            (self.step1_panel, 26),
            (self.step2_panel, 26),
            (self.step3_panel, 26),
            (self.step4_panel, 26),
            (self.settings_panel, 26),
            (self.device_panel, 26),
            (self.settings_updates_panel, 26),
            (self.review_panel, 26),
            (self.live_panel, 26),
        ]

    # ------------------------------------------------------------ UI

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt naming
        """Keep wheel scrolling from silently changing option values."""
        if event.type() == QEvent.Type.Wheel and isinstance(
                watched, (QComboBox, QAbstractSpinBox, QSlider)):
            return True
        return super().eventFilter(watched, event)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt naming
        super().showEvent(event)
        if not self._dwm_applied:
            self._dwm_applied = True
            apply_dwm_titlebar(self)
        if not self._update_check_started:
            self._update_check_started = True
            # Silent background checks, a few seconds after launch so
            # startup stays snappy. They only ever pop up when a
            # newer version is actually found.
            QTimer.singleShot(3000, self._silent_update_checks)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt naming
        super().resizeEvent(event)
        self._layout_step_pills()

    def _layout_step_pills(self) -> None:
        """Wizard step pills: one row of six when they fit, two
        rows of three when they would clip.

        QPushButton's size hint under-reports the themed width
        (QSS padding/border are not counted), so measure the
        label text directly and add the pill's own padding
        (8px a side, set on the buttons), border (3px a side)
        and a small safety margin. The measured font is the
        real runtime font, so no extra allowance for wider
        Windows fonts is needed -- a large margin wrongly
        wrapped the pills to two rows at 1280px on Windows.
        """
        indicator = getattr(self, "_wizard_indicator", None)
        buttons = getattr(self, "wizard_step_buttons", None)
        if indicator is None or not buttons:
            return
        widest = max(
            QFontMetrics(btn.font()).horizontalAdvance(btn.text())
            for btn in buttons)
        pill = widest + 22 + 4
        # Content width beside the 168px sidebar: window minus
        # page margins (32) and the nav spacing (16).
        available = self.width() - 216
        columns = 6 if available >= 6 * pill + 5 * 8 + 16 else 3
        if columns == self._wizard_indicator_columns:
            return
        self._wizard_indicator_columns = columns
        for btn in buttons:
            indicator.removeWidget(btn)
        for i, btn in enumerate(buttons):
            indicator.addWidget(btn, i // columns, i % columns)
        for col in range(6):
            indicator.setColumnStretch(col, 1 if col < columns else 0)

    # ------------------------------------------------------------ drag & drop

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if self._dropped_video(event):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if self._dropped_video(event):
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    @staticmethod
    def _dropped_video(event) -> str | None:
        """The dropped video path, or None when the drag is not one."""
        if not event.mimeData().hasUrls():
            return None
        for url in event.mimeData().urls():
            if url.isLocalFile():
                path = url.toLocalFile()
                if ingestion.is_local_video(path):
                    return path
        return None

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt naming
        path = self._dropped_video(event)
        if path:
            event.acceptProposedAction()
            self.url_edit.setText(path)
            self._on_detect()
        else:
            super().dropEvent(event)

    # Cached ambient-glow background pixmap, keyed by window size;
    # rebuilt only on resize, blitted on every repaint.
    _bg_cache: QPixmap | None = None
    _bg_key: tuple[int, int] | None = None

    def _background(self) -> QPixmap:
        """Cream page with three soft radial pastel glows (peach
        top-left, lilac right, light pink bottom). The translucent
        glass panels let the glow show through; there is no
        backdrop blur (PySide6 QSS cannot do it)."""
        key = (self.width(), self.height())
        if self._bg_cache is not None and self._bg_key == key:
            return self._bg_cache
        pix = QPixmap(self.size())
        pix.fill(QColor("#FFF3E8"))
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = key
        glows = [
            (0.10 * w, -0.05 * h, 0.72 * w, (255, 170, 128), 105),
            (1.02 * w, 0.30 * h, 0.68 * w, (190, 168, 250), 100),
            (0.55 * w, 1.10 * h, 0.60 * w, (255, 183, 197), 70),
        ]
        for cx, cy, radius, (r, g, b), alpha in glows:
            grad = QRadialGradient(cx, cy, radius)
            grad.setColorAt(0.0, QColor(r, g, b, alpha))
            grad.setColorAt(0.55, QColor(r, g, b, alpha // 3))
            grad.setColorAt(1.0, QColor(r, g, b, 0))
            painter.fillRect(pix.rect(), grad)
        painter.end()
        self._bg_cache, self._bg_key = pix, key
        return pix

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt naming
        """Claymorphism page: cream background with soft ambient
        pastel glows and a soft offset shadow behind each glass
        panel (the puffy clay lift). Panel fills/borders are
        painted by the theme."""
        painter = QPainter(self)
        painter.drawPixmap(0, 0, self._background())
        for widget, radius in self._glass:
            if not widget.isVisible():
                continue
            rect = QRect(
                widget.mapTo(self, QPoint(0, 0)), widget.size())
            if rect.isEmpty():
                continue
            for grow, alpha in ((5, 14), (3, 22), (1, 30)):
                shadow = QPainterPath()
                shadow.addRoundedRect(
                    QRectF(rect.adjusted(-grow + 3, -grow + 5,
                                         grow + 3, grow + 5)),
                    radius + grow, radius + grow)
                painter.fillPath(shadow, QColor(150, 100, 140, alpha))
        painter.end()
        super().paintEvent(event)

    def _section(self, title: str):
        """One numbered step of the flow: a Claymorphism pastel
        panel with a bold section header. Panel colours rotate
        peach -> blue -> mint -> lilac. Returns (panel, layout,
        title label)."""
        panel = QWidget()
        panel.setObjectName("panel")
        variants = {"1 — Source": "peach", "2 — Detect": "blue",
                    "3 — Frame": "mint", "4 — Caption": "lilac",
                    "5 — Effects": "peach", "6 — Export": "blue",
                    "2 — Style": "blue", "3 — Review": "mint",
                    "4 — Finished clips": "lilac",
                    "Settings": "blue", "Device & GPU": "mint",
                    "Updates": "lilac"}
        panel.setProperty("variant", variants.get(title, "peach"))
        panel_layout = QVBoxLayout(panel)
        panel_layout.setSpacing(8)
        panel_layout.setContentsMargins(16, 16, 16, 16)
        title_label = QLabel(title)
        title_label.setObjectName("section")
        panel_layout.addWidget(title_label)
        return panel, panel_layout, title_label

    def _build_ui(self) -> None:
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setSpacing(16)
        layout.setContentsMargins(16, 16, 16, 16)

        self.hero_label = QLabel()
        self.hero_label.setObjectName("hero")
        _logo = logo_pixmap()
        if _logo.isNull():
            self.hero_label.setText("Cut2Clip")
        else:
            self.hero_label.setPixmap(
                _logo.scaledToHeight(45, Qt.SmoothTransformation))
        self.hero_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        # The tagline lives below the logo as real text (11px), so it
        # stays crisp at any size; the spaces mimic its wide tracking.
        self.tagline_label = QLabel(
            "C R E A T E .  E D I T .  S H A R E .")
        self.tagline_label.setObjectName("tagline")
        # Logo + tagline share one tight header block so the tagline
        # sits right under the logo, like in the original lockup.
        header = QVBoxLayout()
        header.setSpacing(0)
        header.setContentsMargins(4, 0, 0, 2)
        header.addWidget(self.hero_label)
        header.addWidget(self.tagline_label)
        layout.addLayout(header)

        # Left sidebar navigation: the three pages listed vertically
        # with horizontal labels (QTabWidget.West rendered them as
        # rotated text). A QListWidget + QStackedWidget keeps the
        # text readable and the pages identical.
        self.nav_list = QListWidget()
        self.nav_list.setObjectName("nav")
        self.nav_list.setUniformItemSizes(True)
        self.nav_list.setSpacing(4)
        self.nav_list.setFixedWidth(168)
        self.nav_list.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for label in ("Make Clips", "Live Monitor", "Settings"):
            self.nav_list.addItem(QListWidgetItem(label))
        self.nav_list.setCurrentRow(0)
        self.nav_list.currentRowChanged.connect(self._on_nav_changed)
        self.pages = QStackedWidget()

        # ---- Settings tab: every option, on its own page ----
        # Built first so the Settings section (below) can add its
        # panels to it; the tab itself is added after Live Monitor
        # so the order stays Make Clips, Live Monitor, Settings.
        self.settings_tab = QWidget()
        settings_layout = QVBoxLayout(self.settings_tab)
        settings_layout.setSpacing(8)
        settings_layout.setContentsMargins(8, 8, 8, 8)

        # ---- Tab 0: the flow page, one scrollable page ----
        self.vod_tab = QWidget()
        vod_layout = QVBoxLayout(self.vod_tab)
        vod_layout.setSpacing(0)
        vod_layout.setContentsMargins(0, 0, 0, 0)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        # The window paints its own clay background and panel shadows;
        # scrolling blits the backing store, which would drag the
        # shadows along with the content, so repaint the whole
        # window whenever the page scrolls.
        self._scroll.verticalScrollBar().valueChanged.connect(self.update)
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setSpacing(8)
        content_layout.setContentsMargins(8, 8, 8, 8)
        # Section panels, in flow order — tests read the titles from
        # this list to assert the page order.
        self._flow_sections: list = []

        # Step 1 — Source: paste a link or upload a file.
        step1, s1, t1 = self._section("1 — Source")
        self.step1_panel = step1
        url_row = QHBoxLayout()
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText(
            "Paste a YouTube / Twitch / Facebook URL, or upload a file ...")
        self.detect_button = QPushButton("Detect")
        self.detect_button.setObjectName("primary")
        self.detect_button.clicked.connect(self._on_detect)
        # Enter in the URL field starts Detect too (from the pasted
        # minimal-UI demo); _on_detect ignores re-entry while a probe
        # is running, so this cannot start a second ProbeWorker.
        self.url_edit.returnPressed.connect(self._on_detect)
        self.upload_button = QPushButton("Upload file")
        self.upload_button.setObjectName("secondary")
        self.upload_button.setToolTip(
            "Pick a video file from this PC instead of a link.")
        self.upload_button.clicked.connect(self._on_upload)
        url_row.addWidget(self.url_edit)
        url_row.addWidget(self.detect_button)
        url_row.addWidget(self.upload_button)
        s1.addLayout(url_row)
        self.info_label = QLabel()
        self.info_label.hide()
        self.info_label.setObjectName("info")
        self.info_label.setWordWrap(True)
        s1.addWidget(self.info_label)
        content_layout.addWidget(step1)
        self._flow_sections.append((step1, t1))

        # Settings tab: where clips go and how they are cut.
        step2, s2, t2 = self._section("Settings")
        self.settings_panel = step2
        settings_row = QHBoxLayout()
        settings_row.setSpacing(8)
        out_label = QLabel("Output folder:")
        out_label.setObjectName("option")
        settings_row.addWidget(out_label)
        self.out_edit = QLineEdit()
        self.out_edit.setObjectName("option")
        settings_row.addWidget(self.out_edit)
        browse = QPushButton("Browse")
        browse.setObjectName("secondary")
        browse.clicked.connect(self._on_browse_out)
        settings_row.addWidget(browse)
        self.save_to_button = QPushButton("Save to…")
        self.save_to_button.setObjectName("secondary")
        self.save_to_button.setToolTip(
            "Choose where this run's clips are saved. The folder is "
            "remembered as the output folder.")
        self.save_to_button.clicked.connect(self._on_save_to)
        settings_row.addWidget(self.save_to_button)
        s2.addLayout(settings_row)
        options_row = QHBoxLayout()
        options_row.setSpacing(8)
        model_label = QLabel("Whisper model:")
        model_label.setObjectName("option")
        options_row.addWidget(model_label)
        self.model_combo = QComboBox()
        for text, value in _COMBO_OPTIONS["model"]:
            self.model_combo.addItem(text, value)
        options_row.addWidget(self.model_combo)
        perf_label = QLabel("Performance:")
        perf_label.setObjectName("option")
        options_row.addWidget(perf_label)
        self.performance_combo = QComboBox()
        for text, value in _COMBO_OPTIONS["performance"]:
            self.performance_combo.addItem(text, value)
        self.performance_combo.setToolTip(
            "Auto selects a profile based on available RAM and CPU cores.")
        options_row.addWidget(self.performance_combo)
        device_label = QLabel("Device:")
        device_label.setObjectName("option")
        options_row.addWidget(device_label)
        self.device_combo = QComboBox()
        for text, value in _COMBO_OPTIONS["device"]:
            self.device_combo.addItem(text, value)
        options_row.addWidget(self.device_combo)
        options_row.addStretch()
        s2.addLayout(options_row)
        aspect_row = QHBoxLayout()
        aspect_row.setSpacing(8)
        aspect_label = QLabel("Aspect:")
        aspect_label.setObjectName("option")
        aspect_row.addWidget(aspect_label)
        self.aspect_combo = QComboBox()
        for text, value in _COMBO_OPTIONS["aspect"]:
            self.aspect_combo.addItem(text, value)
        self.aspect_combo.setToolTip(
            "Output shape: vertical 9:16 for Reels/Shorts, square "
            "1:1, or landscape 16:9.")
        aspect_row.addWidget(self.aspect_combo)
        lang_label = QLabel("Language:")
        lang_label.setObjectName("option")
        aspect_row.addWidget(lang_label)
        self.language_combo = QComboBox()
        for text, value in _COMBO_OPTIONS["language"]:
            self.language_combo.addItem(text, value)
        self.language_combo.setToolTip(
            "Caption language for Whisper. Auto detects it; pick a "
            "language when Auto gets it wrong.")
        aspect_row.addWidget(self.language_combo)
        duration_label = QLabel("Clip length:")
        duration_label.setObjectName("option")
        aspect_row.addWidget(duration_label)
        self.duration_spin = QSpinBox()
        self.duration_spin.setRange(10, 120)
        self.duration_spin.setValue(40)
        self.duration_spin.setSuffix(" s")
        self.duration_spin.setToolTip(
            "How long each clip is, 10-120 seconds (40 by default). "
            "Applies to highlight windows and live clips; Detect "
            "again after changing it to re-pick the windows.")
        aspect_row.addWidget(self.duration_spin)
        aspect_row.addStretch()
        s2.addLayout(aspect_row)
        # Presets: platform starting points plus your own saved
        # looks (src/platform_presets.py + src/presets.py). Applying
        # one sets the controls above/below; nothing is processed
        # until you press Detect/Process as usual.
        preset_row = QHBoxLayout()
        preset_row.setSpacing(8)
        preset_label = QLabel("Preset:")
        preset_label.setObjectName("option")
        preset_row.addWidget(preset_label)
        self.preset_combo = QComboBox()
        self._refresh_preset_combo()
        preset_row.addWidget(self.preset_combo)
        self.preset_apply_button = QPushButton("Apply preset")
        self.preset_apply_button.setObjectName("secondary")
        self.preset_apply_button.setToolTip(
            "Set performance, captions, effects, aspect, music "
            "volume and clip length from the chosen preset.")
        self.preset_apply_button.clicked.connect(self._on_apply_preset)
        preset_row.addWidget(self.preset_apply_button)
        self.preset_name_edit = QLineEdit()
        self.preset_name_edit.setPlaceholderText("Name for your preset ...")
        preset_row.addWidget(self.preset_name_edit)
        self.preset_save_button = QPushButton("Save preset")
        self.preset_save_button.setObjectName("secondary")
        self.preset_save_button.setToolTip(
            "Save the current settings under the name on the left.")
        self.preset_save_button.clicked.connect(self._on_save_preset)
        preset_row.addWidget(self.preset_save_button)
        preset_row.addStretch()
        s2.addLayout(preset_row)
        settings_layout.addWidget(step2)

        # Device & GPU: what this machine actually has, and what the
        # last run used. Read-only — the Device combo in the Settings
        # panel above stays the only control that picks the mode.
        device_panel, dp, dt = self._section("Device & GPU")
        self.device_panel = device_panel
        self.device_cpu_label = QLabel()
        self.device_cpu_label.setObjectName("option")
        self.device_cpu_label.setWordWrap(True)
        dp.addWidget(self.device_cpu_label)
        self.device_gpu_label = QLabel()
        self.device_gpu_label.setObjectName("option")
        self.device_gpu_label.setWordWrap(True)
        dp.addWidget(self.device_gpu_label)
        self.device_cuda_label = QLabel()
        self.device_cuda_label.setObjectName("option")
        self.device_cuda_label.setWordWrap(True)
        dp.addWidget(self.device_cuda_label)
        self.device_active_label = QLabel("Active backend: Not run yet")
        self.device_active_label.setObjectName("option")
        self.device_active_label.setWordWrap(True)
        dp.addWidget(self.device_active_label)
        # Shown only when the picked Device mode cannot be honoured
        # (CUDA picked, no CUDA GPU found).
        self.device_warning_label = QLabel()
        self.device_warning_label.setStyleSheet("color: #b3261e;")
        self.device_warning_label.setWordWrap(True)
        self.device_warning_label.setVisible(False)
        dp.addWidget(self.device_warning_label)
        refresh_row = QHBoxLayout()
        refresh_row.setSpacing(8)
        self.device_refresh_button = QPushButton("Refresh")
        self.device_refresh_button.setObjectName("secondary")
        self.device_refresh_button.setToolTip(
            "Re-detect this PC's CPU and GPU.")
        self.device_refresh_button.clicked.connect(self._on_device_refresh)
        refresh_row.addWidget(self.device_refresh_button)
        refresh_row.addStretch()
        dp.addLayout(refresh_row)
        settings_layout.addWidget(device_panel)
        self.device_combo.currentIndexChanged.connect(
            self._update_device_warning)

        # Step 2 — Style: caption look, cinematic effects, music.
        step3, s3, t3 = self._section("2 — Style")
        self.step2_panel = step3
        self._style_layout = s3
        captions_row = QHBoxLayout()
        captions_row.setSpacing(8)
        caption_label = QLabel("Captions:")
        caption_label.setObjectName("option")
        captions_row.addWidget(caption_label)
        self.caption_combo = QComboBox()
        for text, value in _COMBO_OPTIONS["captions"]:
            self.caption_combo.addItem(text, value)
        self.caption_combo.setToolTip(
            "Caption style for every clip: Hormozi, TikTok, Karaoke, "
            "Neon, or Custom for your own font, colours and glow.")
        self.caption_combo.currentIndexChanged.connect(
            self._on_caption_style_changed)
        captions_row.addWidget(self.caption_combo)
        captions_row.addStretch()
        s3.addLayout(captions_row)
        self._captions_row = captions_row
        (self.caption_cards_widget,
         self.caption_card_buttons) = _preset_cards(
            _CAPTION_CARDS,
            lambda v: (self._set_combo(self.caption_combo, v),
                       _sync_cards(self.caption_card_buttons, v)))
        s3.addWidget(self.caption_cards_widget)
        # Custom caption controls: only visible when "Custom" is
        # picked. Font, size, text/highlight/outline colours,
        # outline width and glow (ASS blur) — all of it flows into
        # the ASS style the clip is rendered with.
        self.caption_custom_panel = QWidget()
        custom_layout = QVBoxLayout(self.caption_custom_panel)
        custom_layout.setContentsMargins(0, 4, 0, 0)
        custom_layout.setSpacing(8)
        font_row = QHBoxLayout()
        font_row.setSpacing(8)
        font_label = QLabel("Font:")
        font_label.setObjectName("option")
        font_row.addWidget(font_label)
        self.custom_font_combo = _FontComboBox()
        self.custom_font_combo.setToolTip(
            "Caption font, from the fonts installed on this machine.")
        font_row.addWidget(self.custom_font_combo, 1)
        size_label = QLabel("Size:")
        size_label.setObjectName("option")
        font_row.addWidget(size_label)
        self.custom_size_spin = QSpinBox()
        self.custom_size_spin.setRange(16, 120)
        self.custom_size_spin.setValue(64)
        self.custom_size_spin.setToolTip("Caption font size.")
        font_row.addWidget(self.custom_size_spin)
        custom_layout.addLayout(font_row)
        colour_row = QHBoxLayout()
        colour_row.setSpacing(8)
        colour_label = QLabel("Colours:")
        colour_label.setObjectName("option")
        colour_row.addWidget(colour_label)
        self.custom_primary_button = QPushButton("Text")
        self.custom_primary_button.setToolTip(
            "Colour of the caption text. Click to pick.")
        self.custom_primary_button.clicked.connect(
            lambda: self._on_pick_colour("primary"))
        colour_row.addWidget(self.custom_primary_button)
        self.custom_highlight_button = QPushButton("Highlight")
        self.custom_highlight_button.setToolTip(
            "Colour of the word being spoken right now. Click to pick.")
        self.custom_highlight_button.clicked.connect(
            lambda: self._on_pick_colour("highlight"))
        colour_row.addWidget(self.custom_highlight_button)
        self.custom_outline_button = QPushButton("Outline")
        self.custom_outline_button.setToolTip(
            "Colour of the caption outline. Click to pick.")
        self.custom_outline_button.clicked.connect(
            lambda: self._on_pick_colour("outline"))
        colour_row.addWidget(self.custom_outline_button)
        colour_row.addStretch()
        custom_layout.addLayout(colour_row)
        width_row = QHBoxLayout()
        width_row.setSpacing(8)
        outline_label = QLabel("Outline:")
        outline_label.setObjectName("option")
        width_row.addWidget(outline_label)
        self.custom_outline_spin = QSpinBox()
        self.custom_outline_spin.setRange(0, 12)
        self.custom_outline_spin.setValue(4)
        self.custom_outline_spin.setToolTip("Outline width.")
        width_row.addWidget(self.custom_outline_spin)
        glow_label = QLabel("Glow:")
        glow_label.setObjectName("option")
        width_row.addWidget(glow_label)
        self.custom_blur_spin = QDoubleSpinBox()
        self.custom_blur_spin.setRange(0.0, 5.0)
        self.custom_blur_spin.setSingleStep(0.5)
        self.custom_blur_spin.setValue(0.0)
        self.custom_blur_spin.setToolTip(
            "Glow: softens the caption (ASS blur), 0 = off.")
        width_row.addWidget(self.custom_blur_spin)
        width_row.addStretch()
        custom_layout.addLayout(width_row)
        self._set_colour_button(self.custom_primary_button,
                                self._custom_primary)
        self._set_colour_button(self.custom_highlight_button,
                                self._custom_highlight)
        self._set_colour_button(self.custom_outline_button,
                                self._custom_outline)
        self.caption_custom_panel.setVisible(False)
        s3.addWidget(self.caption_custom_panel)
        effects_row = QHBoxLayout()
        effects_row.setSpacing(8)
        effects_label = QLabel("Effects:")
        effects_label.setObjectName("option")
        effects_row.addWidget(effects_label)
        self.effects_combo = QComboBox()
        for text, value in _COMBO_OPTIONS["effects"]:
            self.effects_combo.addItem(text, value)
        self.effects_combo.setToolTip(
            "Cinematic look for every clip: vignette, warm grade, "
            "film grain, letterbox, or all of them.")
        effects_row.addWidget(self.effects_combo)
        effects_row.addStretch()
        s3.addLayout(effects_row)
        self._effects_row = effects_row
        (self.effects_cards_widget,
         self.effects_card_buttons) = _preset_cards(
            _EFFECT_CARDS,
            lambda v: (self._set_combo(self.effects_combo, v),
                       _sync_cards(self.effects_card_buttons, v)),
            columns=6)
        s3.addWidget(self.effects_cards_widget)
        self.effects_combo.currentIndexChanged.connect(
            lambda _i: _sync_cards(self.effects_card_buttons,
                                   self.effects_combo.currentData()))
        # Music row: an optional track mixed under the voice.
        music_row = QHBoxLayout()
        music_row.setSpacing(8)
        music_label = QLabel("Music:")
        music_label.setObjectName("option")
        music_row.addWidget(music_label)
        self.music_edit = QLineEdit()
        self.music_edit.setObjectName("option")
        self.music_edit.setPlaceholderText("No music — pick an audio file ...")
        music_row.addWidget(self.music_edit)
        music_browse = QPushButton("Browse")
        music_browse.setObjectName("secondary")
        music_browse.setToolTip(
            "Pick a music file to mix under the voice. It ducks "
            "while someone speaks.")
        music_browse.clicked.connect(self._on_browse_music)
        music_row.addWidget(music_browse)
        music_clear = QPushButton("Clear")
        music_clear.setObjectName("secondary")
        music_clear.clicked.connect(self._on_clear_music)
        music_row.addWidget(music_clear)
        music_vol_label = QLabel("Vol:")
        music_vol_label.setObjectName("option")
        music_row.addWidget(music_vol_label)
        self.music_volume_spin = QDoubleSpinBox()
        self.music_volume_spin.setRange(0.0, 1.0)
        self.music_volume_spin.setSingleStep(0.05)
        self.music_volume_spin.setValue(0.25)
        self.music_volume_spin.setToolTip(
            "Music level, 0 = silent, 1 = as loud as the voice.")
        music_row.addWidget(self.music_volume_spin)
        s3.addLayout(music_row)
        self._music_row = music_row
        content_layout.addWidget(step3)
        self._flow_sections.append((step3, t3))

        # Step 3 — Review: pick the best moments, cut them, then
        # play each finished clip back and reframe it if the crop
        # is off.
        step4, s4, t4 = self._section("3 — Review")
        self.step3_panel = step4
        self._review_layout_outer = s4
        # Uniform item sizes: the view skips measuring every item, so
        # long lists stay smooth.
        self.windows_empty_label = QLabel(
            "No windows yet — press Detect on step 1.")
        self.windows_empty_label.setObjectName("muted")
        self.windows_empty_label.setWordWrap(True)
        s4.addWidget(self.windows_empty_label)
        self.windows_list = QListWidget()
        self.windows_list.setUniformItemSizes(True)
        s4.addWidget(self.windows_list)
        vod_buttons = QHBoxLayout()
        vod_buttons.setSpacing(8)
        self.process_button = QPushButton("Process Selected")
        self.process_button.setObjectName("primary")
        self.process_button.setEnabled(False)
        self.process_button.clicked.connect(self._on_process_selected)
        vod_buttons.addWidget(self.process_button)
        self.auto_button = QPushButton("Auto-Clip Top 3")
        self.auto_button.setObjectName("secondary")
        self.auto_button.setEnabled(False)
        self.auto_button.setToolTip(
            "Process the top 3 highlight windows automatically, "
            "no ticking needed.")
        self.auto_button.clicked.connect(self._on_auto_top3)
        vod_buttons.addWidget(self.auto_button)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setObjectName("danger")
        self.cancel_button.setEnabled(False)
        self.cancel_button.setToolTip(
            "Stop this batch: queued clips are dropped and the "
            "clip being made stops at its next progress step. "
            "Finished clips stay.")
        self.cancel_button.clicked.connect(self._on_cancel_batch)
        vod_buttons.addWidget(self.cancel_button)
        vod_buttons.addStretch()
        s4.addLayout(vod_buttons)
        self._vod_buttons = vod_buttons
        self.vod_progress = QProgressBar()
        self.vod_progress.setVisible(False)
        self.vod_progress.setMaximum(100)
        self.vod_progress.setFormat("%p%")
        s4.addWidget(self.vod_progress)
        # Review: play a finished clip, then reframe it if the crop
        # is off. Selecting a clip loads it into the preview; the
        # sliders shift/zoom the tracked crop and Re-render cuts
        # that one clip again with the adjusted framing.
        self.review_panel = QWidget()
        self.review_panel.setObjectName("panel")
        self.review_panel.setProperty("variant", "white")
        review_layout = QVBoxLayout(self.review_panel)
        review_layout.setSpacing(8)
        review_layout.setContentsMargins(16, 8, 16, 8)
        self.preview = ClipPreview()
        self.preview.on_drag = self._on_preview_drag
        self.preview.on_frame = self._on_preview_frame
        review_layout.addWidget(self.preview)
        reframe_row = QHBoxLayout()
        reframe_row.setSpacing(8)
        reframe_row.addWidget(QLabel("Shift:"))
        self.offset_slider = QSlider(Qt.Orientation.Horizontal)
        self.offset_slider.setMinimumHeight(32)
        self.offset_slider.setRange(-100, 100)
        self.offset_slider.setValue(0)
        self.offset_slider.setToolTip(
            "Shift the crop left (-) or right (+) as a percent of "
            "the crop width.")
        reframe_row.addWidget(self.offset_slider, 1)
        reframe_row.addWidget(QLabel("Zoom:"))
        self.zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self.zoom_slider.setMinimumHeight(32)
        self.zoom_slider.setRange(100, 200)
        self.zoom_slider.setValue(100)
        self.zoom_slider.setToolTip("Zoom into the crop (100% = as cut).")
        reframe_row.addWidget(self.zoom_slider, 1)
        self.reframe_button = QPushButton("Re-render")
        self.reframe_button.setObjectName("secondary")
        self.reframe_button.setToolTip(
            "Cut this clip again with the shift/zoom above.")
        self.reframe_button.setEnabled(False)
        self.reframe_button.clicked.connect(self._on_reframe)
        reframe_row.addWidget(self.reframe_button)
        review_layout.addLayout(reframe_row)
        # Keyframes: drag the video to set one at the playhead, or
        # use the button to set one from the Shift/Zoom sliders.
        # Re-render interpolates the framing between them.
        keyframe_row = QHBoxLayout()
        keyframe_row.setSpacing(8)
        self.add_keyframe_button = QPushButton("Add keyframe")
        self.add_keyframe_button.setObjectName("secondary")
        self.add_keyframe_button.setToolTip(
            "Set a keyframe at the playhead from the Shift/Zoom sliders.")
        self.add_keyframe_button.setEnabled(False)
        self.add_keyframe_button.clicked.connect(self._on_add_keyframe)
        keyframe_row.addWidget(self.add_keyframe_button)
        self.clear_keyframes_button = QPushButton("Clear keyframes")
        self.clear_keyframes_button.setObjectName("secondary")
        self.clear_keyframes_button.setToolTip(
            "Drop all keyframes; framing follows Shift/Zoom again.")
        self.clear_keyframes_button.setEnabled(False)
        self.clear_keyframes_button.clicked.connect(self._on_clear_keyframes)
        keyframe_row.addWidget(self.clear_keyframes_button)
        self.keyframe_label = QLabel("No keyframes")
        self.keyframe_label.setObjectName("muted")
        keyframe_row.addWidget(self.keyframe_label, 1)
        review_layout.addLayout(keyframe_row)
        # Visual keyframe timeline (src/keyframe_editor.py), synced
        # with the keyframe list above in both directions.
        self.keyframe_timeline = TimelineWidget(max_time=40.0)
        self.keyframe_timeline.keyframes_changed.connect(
            self._on_timeline_keyframes)
        self.keyframe_timeline.apply_requested.connect(
            self._on_apply_keyframes)
        self.aspect_combo.currentIndexChanged.connect(
            lambda _i: self._sync_preview_aspect())
        self._sync_preview_aspect()
        review_layout.addWidget(self.keyframe_timeline)
        # Manual frames: place the main video frame and the
        # webcam (facecam) frame by hand -- drag/resize on the
        # output canvas, pick each source crop, presets for
        # split/PiP/full. Apply re-renders with that layout
        # instead of auto-framing/keyframes.
        self.manual_frames = ManualFramesEditor()
        self.manual_frames.set_can_apply(False)
        self.manual_frames.apply_requested.connect(
            self._on_apply_manual_frames)
        self._sync_preview_aspect()
        review_layout.addWidget(self.manual_frames)
        # Finished-clip extras: a thumbnail frame and the audio
        # tracks (full/voice/music) beside the selected clip.
        extras_row = QHBoxLayout()
        extras_row.setSpacing(8)
        self.thumbnail_button = QPushButton("Save thumbnail")
        self.thumbnail_button.setObjectName("secondary")
        self.thumbnail_button.setToolTip(
            "Save a thumbnail image from the selected clip into a "
            "_thumbnails folder beside it.")
        self.thumbnail_button.setEnabled(False)
        self.thumbnail_button.clicked.connect(self._on_save_thumbnail)
        extras_row.addWidget(self.thumbnail_button)
        self.extract_audio_button = QPushButton("Extract audio")
        self.extract_audio_button.setObjectName("secondary")
        self.extract_audio_button.setToolTip(
            "Extract the selected clip's audio beside it: full, "
            "voice-leaning and music-leaning tracks.")
        self.extract_audio_button.setEnabled(False)
        self.extract_audio_button.clicked.connect(self._on_extract_audio)
        extras_row.addWidget(self.extract_audio_button)
        extras_row.addStretch()
        review_layout.addLayout(extras_row)
        self._extras_row = extras_row
        self._review_inner_layout = review_layout
        s4.addWidget(self.review_panel)
        content_layout.addWidget(step4)
        self._flow_sections.append((step4, t4))

        # Step 4 — Finished clips: open them, post them.
        step5, s5, t5 = self._section("4 — Finished clips")
        self.step4_panel = step5
        self.finished_label = QLabel("Finished Clips (Double-Click to Open):")
        self.finished_label.setObjectName("chip")
        finished_row = QHBoxLayout()
        finished_row.addWidget(self.finished_label)
        finished_row.addStretch()
        s5.addLayout(finished_row)
        self.outputs_list = QListWidget()
        self.outputs_list.setUniformItemSizes(True)
        self.outputs_list.setObjectName("glass")
        self.outputs_list.itemDoubleClicked.connect(self._on_open_output)
        # currentItemChanged covers mouse and keyboard selection;
        # itemClicked as well would load the preview twice per click.
        self.outputs_list.currentItemChanged.connect(
            lambda current, _previous: self._on_output_selected(current))
        s5.addWidget(self.outputs_list)
        content_layout.addWidget(step5)
        self._flow_sections.append((step5, t5))

        # Updates: yt-dlp and Cut2Clip versions, on the Settings tab.
        updates_panel, up, tu = self._section("Updates")
        self.settings_updates_panel = updates_panel
        # yt-dlp row: installed version, check for a newer one, update it.
        ytdlp_row = QHBoxLayout()
        ytdlp_row.setSpacing(8)
        self.ytdlp_label = QLabel()
        self.ytdlp_label.setObjectName("option")
        self._refresh_ytdlp_label()
        ytdlp_row.addWidget(self.ytdlp_label)
        self.ytdlp_check_button = QPushButton("Check")
        self.ytdlp_check_button.setObjectName("secondary")
        self.ytdlp_check_button.setToolTip(
            "Check whether a newer yt-dlp is available on PyPI.")
        self.ytdlp_check_button.clicked.connect(self._on_ytdlp_check)
        ytdlp_row.addWidget(self.ytdlp_check_button)
        self.ytdlp_update_button = QPushButton("Update")
        self.ytdlp_update_button.setObjectName("secondary")
        self.ytdlp_update_button.setToolTip(
            "Update yt-dlp to the latest version.")
        self.ytdlp_update_button.setEnabled(False)
        self.ytdlp_update_button.clicked.connect(self._on_ytdlp_update)
        ytdlp_row.addWidget(self.ytdlp_update_button)
        ytdlp_row.addStretch()
        up.addLayout(ytdlp_row)
        # App row: this version, check for a newer Cut2Clip release.
        app_row = QHBoxLayout()
        app_row.setSpacing(8)
        self.app_version_label = QLabel(f"Cut2Clip v{__version__}")
        self.app_version_label.setObjectName("option")
        app_row.addWidget(self.app_version_label)
        self.app_check_button = QPushButton("Check for updates")
        self.app_check_button.setObjectName("secondary")
        self.app_check_button.setToolTip(
            "Check whether a newer Cut2Clip is available on GitHub.")
        self.app_check_button.clicked.connect(self._on_app_check)
        app_row.addWidget(self.app_check_button)
        app_row.addStretch()
        up.addLayout(app_row)
        settings_layout.addWidget(updates_panel)
        settings_layout.addStretch()

        for _lab in self.settings_tab.findChildren(QLabel):
            if _lab.objectName() == "option" and _lab.text().endswith(":"):
                _lab.setMinimumWidth(108)
        for _combo in self.settings_tab.findChildren(QComboBox):
            _combo.setMinimumWidth(132)
        self._build_wizard(vod_layout, content, content_layout)
        self.pages.addWidget(self.vod_tab)

        # ---- Tab 1: Live Monitor ----
        self.live_tab = QWidget()
        live_outer = QVBoxLayout(self.live_tab)
        live_outer.setContentsMargins(8, 8, 8, 8)
        live_panel = QWidget()
        self.live_panel = live_panel
        live_panel.setObjectName("panel")
        live_panel.setProperty("variant", "peach")
        live_outer.addWidget(live_panel)
        live_layout = QVBoxLayout(live_panel)
        live_layout.setSpacing(16)
        live_layout.setContentsMargins(16, 16, 16, 16)
        # Header: title + plain-language subtitle on one row.
        live_header = QHBoxLayout()
        live_header.setSpacing(16)
        live_title = QLabel("Live Monitor")
        live_title.setObjectName("section")
        live_header.addWidget(live_title)
        live_header.addStretch()
        live_layout.addLayout(live_header)
        # Controls: threshold + level + presets grouped together,
        # Start button anchored right at a comfortable size.
        live_controls = QHBoxLayout()
        live_controls.setSpacing(8)
        _thr = QLabel("Spike threshold:")
        _thr.setObjectName("option")
        live_controls.addWidget(_thr)
        self.z_spin = QDoubleSpinBox()
        self.z_spin.setRange(1.0, 5.0)
        self.z_spin.setSingleStep(0.5)
        self.z_spin.setValue(2.5)
        self.z_spin.setFixedWidth(92)
        self.z_spin.setMinimumHeight(38)
        self.z_spin.setToolTip(
            "How big a chat burst must be to cut a clip. "
            "Lower catches smaller moments; higher catches "
            "only the biggest ones. "
            "Low is below 2.0, Medium 2.0\u20133.0, High above 3.0.")
        self.z_level_label = QLabel()
        self.z_level_label.setObjectName("chip")
        self.z_level_label.setText(self._z_level_text(self.z_spin.value()))
        self.z_spin.valueChanged.connect(self._on_z_changed)
        live_controls.addWidget(self.z_spin)
        self.z_level_label.hide()
        live_controls.addSpacing(12)
        self.live_preset_buttons = {}
        for name, value in (("low", 1.5), ("medium", 2.5), ("high", 3.5)):
            btn = QPushButton(name.capitalize())
            btn.setObjectName("secondary")
            btn.setMinimumWidth(84)
            btn.setMinimumHeight(38)
            btn.setToolTip(f"Spike threshold {value} ({name}).")
            btn.clicked.connect(
                lambda _c=False, v=value: self.z_spin.setValue(v))
            live_controls.addWidget(btn)
            self.live_preset_buttons[name] = btn
        live_controls.addStretch()
        self.live_button = QPushButton("Start Monitoring")
        self.live_button.setObjectName("accent")
        self.live_button.setMinimumWidth(180)
        self.live_button.setMinimumHeight(42)
        self.live_button.setEnabled(False)
        self.live_button.clicked.connect(self._on_live_toggle)
        live_controls.addWidget(self.live_button)
        live_layout.addLayout(live_controls)
        # Log header row with Clear log beside its label.
        log_header = QHBoxLayout()
        log_header.setSpacing(8)
        _log_label = QLabel("Monitor log")
        _log_label.setObjectName("option")
        log_header.addWidget(_log_label)
        log_header.addStretch()
        self.live_log = QPlainTextEdit()
        self.live_log.setReadOnly(True)
        self.live_log.setPlaceholderText(
"Chat spikes and saved clips appear here.")
        self.clear_live_log_button = QPushButton("Clear log")
        self.clear_live_log_button.setObjectName("secondary")
        self.clear_live_log_button.setMinimumWidth(96)
        self.clear_live_log_button.setMinimumHeight(34)
        self.clear_live_log_button.clicked.connect(self.live_log.clear)
        log_header.addWidget(self.clear_live_log_button)
        live_layout.addLayout(log_header)
        self.live_log.setMinimumHeight(120)
        live_layout.addWidget(self.live_log, 3)
        self.live_progress = QProgressBar()
        self.live_progress.setVisible(False)
        self.live_progress.setMaximum(100)
        self.live_progress.setFormat("%p%")
        live_layout.addWidget(self.live_progress)
        _clips_label = QLabel("Live clips")
        _clips_label.setObjectName("option")
        live_layout.addWidget(_clips_label)
        self.live_clips = QListWidget()
        self.live_clips.setUniformItemSizes(True)
        self.live_clips.setMinimumHeight(96)
        live_layout.addWidget(self.live_clips, 2)
        # Summary as a white info card so it reads as status.
        self.live_detail_label = QLabel()
        self.live_detail_label.setObjectName("info")
        self.live_detail_label.setWordWrap(True)
        live_layout.addWidget(self.live_detail_label)
        # Live summary counts this list; keep it current as clips
        # are added/removed (wizard details are built before this tab).
        self.live_clips.model().rowsInserted.connect(
            lambda *_a: self._refresh_page_details())
        self.live_clips.model().rowsRemoved.connect(
            lambda *_a: self._refresh_page_details())
        self.pages.addWidget(self.live_tab)
        self.pages.addWidget(self.settings_tab)

        nav_row = QHBoxLayout()
        nav_row.setSpacing(16)
        nav_row.setContentsMargins(0, 0, 0, 0)
        nav_row.addWidget(self.nav_list)
        nav_row.addWidget(self.pages, 1)
        layout.addLayout(nav_row)

        self.statusBar().showMessage("Ready.")
        self.setCentralWidget(central)
        self._apply_accessible_names()

    # ------------------------------------------------------------ wizard
    _WIZARD_STEPS = ("Source", "Detect", "Frame", "Caption",
                     "Effects", "Export")
    _WIZARD_HINTS = (
        "Paste a link or upload a file, then Detect.",
        "Tick the moments you want.",
        "Set the frame.",
        "Pick a caption style.",
        "Pick effects and music.",
        "Render your clips.",
    )

    def _wizard_page(self, panel):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.addWidget(panel, 1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(page)
        scroll.verticalScrollBar().valueChanged.connect(self.update)
        return scroll

    def _build_wizard(self, vod_layout, content, content_layout):
        """Re-home the existing panels into a clean 6-step wizard.

        One job per page; every control keeps its original wiring.
        Source / finished panels move whole; Style splits into
        Caption + Effects; Review splits into Detect + Frame, with
        render controls and finished clips on Export.
        """
        # Detach panels from the old single scroll page.
        for panel, _t in list(self._flow_sections):
            content_layout.removeWidget(panel)
            panel.setParent(None)
        # Split Style -> Caption / Effects rows.
        for row in (self._captions_row, self._effects_row,
                    self._music_row):
            self._style_layout.removeItem(row)
        self._style_layout.removeWidget(self.caption_custom_panel)
        self._style_layout.removeWidget(self.caption_cards_widget)
        self._style_layout.removeWidget(self.effects_cards_widget)
        # Split Review -> Detect widgets / Frame panel / Export row.
        for widget in (self.windows_empty_label, self.windows_list,
                       self.vod_progress):
            self._review_layout_outer.removeWidget(widget)
        self._review_layout_outer.removeItem(self._vod_buttons)
        self._review_layout_outer.removeWidget(self.review_panel)
        self._review_inner_layout.removeItem(self._extras_row)

        detect_panel, dl, dt = self._section("2 — Detect")
        self.windows_list.setMinimumHeight(240)
        dl.addWidget(self.windows_empty_label)
        dl.addWidget(self.windows_list)
        frame_panel, fl, ft = self._section("3 — Frame")
        fl.addWidget(self.review_panel)
        caption_panel, cl, ct = self._section("4 — Caption")
        cl.addLayout(self._captions_row)
        cl.addWidget(self.caption_cards_widget)
        cl.addWidget(self.caption_custom_panel)
        effects_panel, el, et = self._section("5 — Effects")
        el.addLayout(self._effects_row)
        el.addWidget(self.effects_cards_widget)
        el.addLayout(self._music_row)
        el.addLayout(self._extras_row)
        export_panel, xl, xt = self._section("6 — Export")
        finished_title = self.step4_panel.layout().itemAt(0).widget()
        if finished_title is not None:
            finished_title.setText("Finished clips")
        # One heading only: the old "Finished Clips (Double-Click
        # to Open):" line duplicates it inside Export.
        self.finished_label.setText("")
        self.finished_label.hide()
        self.finished_label.setObjectName("muted")
        self.outputs_list.setMinimumHeight(220)
        xl.addLayout(self._vod_buttons)
        xl.addWidget(self.vod_progress)
        xl.addWidget(self.step4_panel)
        self._add_page_details(dl, fl, cl, el, xl)
        # Short pages: keep controls at the top of the filled
        # panel instead of stretching them vertically.
        for _panel in (self.step1_panel, caption_panel, effects_panel):
            _panel.layout().addStretch()
        # Finished sub-panel keeps its own heading inside Export.
        panels = [(self.step1_panel, self._flow_sections[0][1]),
                  (detect_panel, dt), (frame_panel, ft),
                  (caption_panel, ct), (effects_panel, et),
                  (export_panel, xt)]
        self._flow_sections = panels
        self.wizard_panels = [p for p, _t in panels]
        for old in (self.step2_panel, self.step3_panel):
            old.hide()
            old.deleteLater()
        content.hide()
        content.deleteLater()

        # Step indicator: numbered pills, current one primary.
        # A grid so narrow windows reflow to two rows of three
        # instead of squeezing the labels until they clip.
        indicator = QGridLayout()
        indicator.setSpacing(8)
        indicator.setContentsMargins(8, 8, 8, 0)
        self._wizard_indicator = indicator
        self._wizard_indicator_columns = None
        self.wizard_step_buttons = []
        for i, name in enumerate(self._WIZARD_STEPS):
            btn = QPushButton(f"{i + 1} {name}")
            btn.setObjectName("secondary")
            btn.setAccessibleName(f"Step {i + 1}: {name}")
            btn.setSizePolicy(QSizePolicy.Policy.Expanding,
                              QSizePolicy.Policy.Fixed)
            # Slimmer horizontal padding than the theme's 16px
            # so six full labels fit one row at normal widths
            # on wider Windows fonts.
            btn.setStyleSheet("QPushButton { padding: 8px 8px; }")
            btn.clicked.connect(lambda _c=False, i=i: self._wizard_jump(i))
            self.wizard_step_buttons.append(btn)
        self._layout_step_pills()
        vod_layout.addLayout(indicator)

        self.wizard_stack = QStackedWidget()
        for panel, _t in panels:
            self.wizard_stack.addWidget(self._wizard_page(panel))
        self._scroll = self.wizard_stack.widget(0)
        vod_layout.addWidget(self.wizard_stack, 1)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.setContentsMargins(8, 0, 8, 8)
        self.wizard_back_button = QPushButton("← Back")
        self.wizard_back_button.setObjectName("secondary")
        self.wizard_back_button.clicked.connect(
            lambda: self._wizard_go(self.wizard_stack.currentIndex() - 1))
        footer.addWidget(self.wizard_back_button)
        self.wizard_hint_label = QLabel()
        self.wizard_hint_label.setObjectName("muted")
        self.wizard_hint_label.setWordWrap(True)
        footer.addWidget(self.wizard_hint_label, 1)
        self.wizard_next_button = QPushButton("Next →")
        self.wizard_next_button.setObjectName("primary")
        self.wizard_next_button.clicked.connect(
            lambda: self._wizard_go(self.wizard_stack.currentIndex() + 1))
        footer.addWidget(self.wizard_next_button)
        vod_layout.addLayout(footer)

        self.url_edit.textChanged.connect(lambda _t: self._refresh_wizard())
        self.windows_list.model().rowsInserted.connect(
            lambda *_a: self._refresh_wizard())
        self.windows_list.model().rowsRemoved.connect(
            lambda *_a: self._refresh_wizard())
        self._refresh_wizard()


    @staticmethod
    def _detail_label() -> QLabel:
        label = QLabel()
        label.setObjectName("muted")
        label.setWordWrap(True)
        return label

    @staticmethod
    def _detail_button(text, tip, slot) -> QPushButton:
        btn = QPushButton(text)
        btn.setObjectName("secondary")
        btn.setToolTip(tip)
        btn.clicked.connect(slot)
        return btn

    def _add_page_details(self, dl, fl, cl, el, xl) -> None:
        """Maximum useful detail per page, one topic per page:
        a live summary line plus the quick actions that page was
        missing. Summaries refresh from _refresh_page_details."""
        # 1 Source: paste/clear + what will be cut.
        s1 = self.step1_panel.layout()
        row = QHBoxLayout(); row.setSpacing(8)
        self.paste_source_button = self._detail_button(
            "Paste link", "Paste a link or file path from the clipboard.",
            self._on_paste_source)
        self.clear_source_button = self._detail_button(
            "Clear", "Clear the source link/file.", self._on_clear_source)
        row.addWidget(self.paste_source_button)
        row.addWidget(self.clear_source_button); row.addStretch()
        s1.addLayout(row)
        self.source_detail_label = self._detail_label(); s1.addWidget(self.source_detail_label)
        # 2 Detect: selection actions + count.
        row = QHBoxLayout(); row.setSpacing(8)
        self.select_all_button = self._detail_button(
            "Select all", "Tick every highlight window.",
            lambda: self._set_window_checks("all"))
        self.select_none_button = self._detail_button(
            "Select none", "Untick every highlight window.",
            lambda: self._set_window_checks("none"))
        self.select_top3_button = self._detail_button(
            "Top 3 only", "Tick only the three best windows.",
            lambda: self._set_window_checks("top3"))
        for b in (self.select_all_button, self.select_none_button,
                  self.select_top3_button):
            row.addWidget(b)
        row.addStretch(); dl.addLayout(row)
        self.detect_summary_label = self._detail_label(); dl.addWidget(self.detect_summary_label)
        # 3 Frame: summary + reset, above the editors.
        row = QHBoxLayout(); row.setSpacing(8)
        self.frame_summary_label = self._detail_label()
        row.addWidget(self.frame_summary_label, 1)
        self.reset_framing_button = self._detail_button(
            "Reset shift/zoom", "Back to Shift 0%, Zoom 100%.",
            self._on_reset_framing)
        row.addWidget(self.reset_framing_button)
        fl.insertLayout(1, row)
        # 4 Caption: sample preview + plain-language detail.
        self.caption_preview_label = QLabel("THIS IS HUGE")
        self.caption_preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.caption_preview_label.setMinimumHeight(54)
        self.caption_preview_label.setStyleSheet(
            "background:#241430;color:white;border-radius:14px;"
            "font-size:24px;font-weight:800;padding:8px;")
        cl.addWidget(self.caption_preview_label)
        self.caption_detail_label = self._detail_label(); cl.addWidget(self.caption_detail_label)
        # 5 Effects: before/after compare + what the look/music do.
        compare = QHBoxLayout(); compare.setSpacing(8)
        self.effect_before_label = QLabel(); self.effect_after_label = QLabel()
        self.effect_before_caption = QLabel("Original")
        self.effect_after_caption = QLabel("With effect")
        for lab, cap in ((self.effect_before_label, self.effect_before_caption),
                         (self.effect_after_label, self.effect_after_caption)):
            lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lab.setMinimumSize(240, 135)
            lab.setStyleSheet("border-radius:14px;background:#241430;")
            cap.setAlignment(Qt.AlignmentFlag.AlignCenter)
            cap.setObjectName("muted")
            col = QVBoxLayout(); col.setSpacing(4)
            col.addWidget(lab); col.addWidget(cap)
            compare.addLayout(col, 1)
        el.addLayout(compare)
        self._effect_preview_value = None
        self.effects_detail_label = self._detail_label(); el.addWidget(self.effects_detail_label)
        # 6 Export: full recipe summary + open folder.
        self.export_summary_label = self._detail_label(); xl.addWidget(self.export_summary_label)
        row = QHBoxLayout(); row.setSpacing(8)
        self.open_output_folder_button = self._detail_button(
            "Open output folder", "Open where finished clips are saved.",
            self._on_open_output_folder)
        row.addWidget(self.open_output_folder_button); row.addStretch()
        xl.addLayout(row)
        # Settings: reset everything to defaults.
        row = QHBoxLayout(); row.setSpacing(8)
        self.reset_defaults_button = self._detail_button(
            "Reset defaults",
            "Clip length 40s, Hormozi captions, no effects/music, "
            "vertical, auto language/device/performance.",
            self._on_reset_defaults)
        row.addWidget(self.reset_defaults_button); row.addStretch()
        self.settings_panel.layout().addLayout(row)
        # Refresh summaries when anything they describe changes.
        self.url_edit.textChanged.connect(lambda _t: self._refresh_page_details())
        self.windows_list.itemChanged.connect(lambda _i: self._refresh_page_details())
        self.outputs_list.model().rowsInserted.connect(lambda *_a: self._refresh_page_details())
        self.outputs_list.model().rowsRemoved.connect(lambda *_a: self._refresh_page_details())
        for combo in (self.aspect_combo, self.language_combo,
                      self.caption_combo, self.effects_combo,
                      self.model_combo, self.device_combo,
                      self.performance_combo):
            combo.currentIndexChanged.connect(lambda _i: self._refresh_page_details())
        for spin in (self.duration_spin, self.music_volume_spin,
                     self.custom_size_spin):
            spin.valueChanged.connect(lambda _v: self._refresh_page_details())
        self.music_edit.textChanged.connect(lambda _t: self._refresh_page_details())
        self.out_edit.textChanged.connect(lambda _t: self._refresh_page_details())
        self.offset_slider.valueChanged.connect(lambda _v: self._refresh_page_details())
        self.zoom_slider.valueChanged.connect(lambda _v: self._refresh_page_details())
        self._refresh_page_details()

    def _set_info(self, text: str) -> None:
        self.info_label.setText(text)
        self.info_label.setVisible(bool(text))

    @staticmethod
    def _set_label(label, text: str) -> None:
        if label is not None and label.text() != text:
            label.setText(text)

    def _refresh_page_details(self) -> None:
        if not hasattr(self, "source_detail_label"):
            return
        source = self.url_edit.text().strip()
        if source:
            host = QUrl(source).host() or os.path.basename(source) or source
            src = f"Source: {host}"
        else:
            src = "No source"
        self._set_label(self.source_detail_label,
            f"{src} · {self.duration_spin.value()}s · "
            f"{self.aspect_combo.currentText()}")
        total = self.windows_list.count()
        selected = sum(
            self.windows_list.item(i).checkState() == Qt.CheckState.Checked
            for i in range(total))
        self._set_label(self.detect_summary_label,
            f"{selected} of {total} selected" if total else
            "No windows yet")
        for b in (self.select_all_button, self.select_none_button,
                  self.select_top3_button):
            b.setEnabled(total > 0)
        busy = getattr(self, "_current_vod_worker", None) is not None \
            or bool(getattr(self, "_pending", []))
        if not busy:
            self.process_button.setEnabled(selected > 0)
            self.auto_button.setEnabled(total > 0)
        self._set_label(self.frame_summary_label,
            f"Shift {self.offset_slider.value():+d}% · "
            f"Zoom {self.zoom_slider.value()}%")
        self._set_label(self.caption_detail_label,
            self.caption_combo.currentText())
        music = self.music_edit.text().strip()
        music_text = (f"Music: {os.path.basename(music)}"
                      if music else "Music: none")
        if getattr(self, "_effect_preview_value", None) != self.effects_combo.currentData():
            self._effect_preview_value = self.effects_combo.currentData()
            self.effect_before_label.setPixmap(self._effect_sample_pixmap("none"))
            self.effect_after_label.setPixmap(
                self._effect_sample_pixmap(self._effect_preview_value))
            self._set_label(self.effect_after_caption,
                            f"With effect: {self.effects_combo.currentText()}")
        self._set_label(self.effects_detail_label,
            f"{self.effects_combo.currentText()} · {music_text}")
        self._set_label(self.export_summary_label,
            f"{self.duration_spin.value()}s · "
            f"{self.aspect_combo.currentText()} · "
            f"{self.caption_combo.currentText()} · "
            f"{self.effects_combo.currentText()} · "
            f"{selected} selected · {self.outputs_list.count()} finished")
        live = getattr(self, "live_detail_label", None)
        if live is not None:
            self._set_label(live,
                f"Threshold {self.z_spin.value():.1f} "
                f"({self._z_level_text(self.z_spin.value())}) · "
                f"{self.live_clips.count()} live clips")


    @staticmethod
    def _effect_sample_pixmap(effect: str) -> QPixmap:
        """Sample frame with the chosen look approximated, for the
        Effects before/after compare. Real render uses ffmpeg."""
        img = QImage(320, 180, QImage.Format.Format_RGB32)
        painter = QPainter(img)
        grad = QLinearGradient(0, 0, 320, 180)
        grad.setColorAt(0, QColor("#7B5EA7")); grad.setColorAt(1, QColor("#FF8B6B"))
        painter.fillRect(img.rect(), grad)
        painter.setBrush(QColor("#FFE3EE")); painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(128, 38, 64, 64)
        painter.setBrush(QColor("#C22E63")); painter.drawRoundedRect(105, 108, 110, 52, 18, 18)
        painter.setPen(QColor("white")); painter.setFont(QFont("Arial", 17, QFont.Weight.Bold))
        painter.drawText(img.rect(), Qt.AlignmentFlag.AlignCenter, "SAMPLE")
        painter.end()
        if effect == "zoom_punch":
            img = img.copy(45, 25, 230, 130).scaled(320, 180)
        elif effect == "shake":
            shifted = QImage(320, 180, QImage.Format.Format_RGB32)
            shifted.fill(QColor("#241430")); pp = QPainter(shifted)
            pp.drawImage(10, -6, img); pp.end(); img = shifted
        elif effect in ("flash", "glow"):
            painter = QPainter(img)
            painter.fillRect(img.rect(), QColor(255, 255, 255, 105 if effect == "flash" else 55))
            painter.end()
        elif effect == "blur_bg":
            img = img.scaled(40, 23).scaled(320, 180)
            painter = QPainter(img); painter.drawImage(95, 25, img.copy(95, 25, 130, 130)); painter.end()
        elif effect in ("vignette", "cinematic"):
            painter = QPainter(img)
            for i in range(28):
                painter.setPen(QPen(QColor(0, 0, 0, 7), 2))
                painter.drawRect(i, i, 320 - 2 * i, 180 - 2 * i)
            if effect == "cinematic":
                painter.fillRect(img.rect(), QColor(255, 150, 60, 35))
            painter.end()
        elif effect == "grade":
            painter = QPainter(img); painter.fillRect(img.rect(), QColor(255, 140, 50, 55)); painter.end()
        elif effect == "grain":
            painter = QPainter(img)
            for x in range(0, 320, 7):
                for y in range(0, 180, 7):
                    v = (x * 37 + y * 17) % 90
                    painter.fillRect(x, y, 2, 2, QColor(v, v, v, 110))
            painter.end()
        elif effect == "letterbox":
            painter = QPainter(img)
            painter.fillRect(0, 0, 320, 28, QColor("black"))
            painter.fillRect(0, 152, 320, 28, QColor("black")); painter.end()
        return QPixmap.fromImage(img)

    def _on_paste_source(self) -> None:
        text = QApplication.clipboard().text().strip()
        if text:
            self.url_edit.setText(text)
            self.statusBar().showMessage("Link pasted — press Detect.")
        else:
            self.statusBar().showMessage("Clipboard is empty.")

    def _on_clear_source(self) -> None:
        self.url_edit.clear()
        self._set_info("")
        self._refresh_page_details()

    def _set_window_checks(self, mode: str) -> None:
        for i in range(self.windows_list.count()):
            checked = mode == "all" or (mode == "top3" and i < 3)
            self.windows_list.item(i).setCheckState(
                Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self._refresh_page_details()

    def _on_reset_framing(self) -> None:
        self.offset_slider.setValue(0)
        self.zoom_slider.setValue(100)
        self._refresh_page_details()

    def _on_open_output_folder(self) -> None:
        folder = self.out_edit.text().strip()
        if folder:
            os.makedirs(folder, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def _on_reset_defaults(self) -> None:
        self._set_combo(self.model_combo, "tiny")
        self._set_combo(self.caption_combo, "hormozi")
        self._set_combo(self.device_combo, "auto")
        self._set_combo(self.performance_combo, "auto")
        self._set_combo(self.aspect_combo, "vertical")
        self._set_combo(self.language_combo, None)
        self._set_combo(self.effects_combo, "none")
        self.duration_spin.setValue(40)
        self.music_edit.clear()
        self.music_volume_spin.setValue(0.25)
        self.z_spin.setValue(2.5)
        self._on_caption_style_changed()
        _sync_cards(self.effects_card_buttons, "none")
        self._refresh_page_details()
        self.statusBar().showMessage("Settings reset to defaults.")

    def _wizard_valid(self, step: int) -> bool:
        if step == 0:
            return bool(self.url_edit.text().strip())
        if step == 1:
            return self.windows_list.count() > 0 or \
                self.outputs_list.count() > 0
        return True

    def _wizard_go(self, step: int) -> None:
        step = max(0, min(step, len(self._WIZARD_STEPS) - 1))
        self.wizard_stack.setCurrentIndex(step)
        self._scroll = self.wizard_stack.widget(step)
        self._refresh_wizard()

    def _wizard_jump(self, step: int) -> None:
        current = self.wizard_stack.currentIndex()
        if step <= current or all(
                self._wizard_valid(s) for s in range(step)):
            self._wizard_go(step)
        else:
            self.statusBar().showMessage(
                "Finish the earlier step first: "
                + self._WIZARD_HINTS[
                    next(s for s in range(step)
                         if not self._wizard_valid(s))])

    def _refresh_wizard(self) -> None:
        if not hasattr(self, "wizard_stack"):
            return
        step = self.wizard_stack.currentIndex()
        self._refresh_windows_empty_state()
        if getattr(self, "_wizard_polished_step", None) != step:
            self._wizard_polished_step = step
            for i, btn in enumerate(self.wizard_step_buttons):
                btn.setObjectName("primary" if i == step else "secondary")
                _repolish(btn)
        self.wizard_back_button.setEnabled(step > 0)
        last = step == len(self._WIZARD_STEPS) - 1
        self.wizard_next_button.setEnabled(
            not last and self._wizard_valid(step))
        self.wizard_next_button.setText("Next →")
        hint = self._WIZARD_HINTS[step]
        self.wizard_hint_label.setText(hint)

    def _apply_accessible_names(self) -> None:
        """ECC Minor: every interactive control gets an accessible
        name, so screen readers announce more than the current
        value (combos/spins/sliders have no text of their own)."""
        names = {
            "nav_list": "Main navigation",
            "url_edit": "Video or live stream URL",
            "out_edit": "Output folder",
            "music_edit": "Background music file",
            "model_combo": "Whisper model",
            "performance_combo": "Performance profile",
            "device_combo": "Processing device",
            "aspect_combo": "Output aspect ratio",
            "language_combo": "Caption language",
            "duration_spin": "Clip length in seconds",
            "preset_combo": "Preset",
            "preset_name_edit": "New preset name",
            "caption_combo": "Caption style",
            "custom_font_combo": "Custom caption font",
            "custom_size_spin": "Custom caption size",
            "custom_outline_spin": "Custom caption outline width",
            "custom_blur_spin": "Custom caption glow",
            "effects_combo": "Effects preset",
            "music_volume_spin": "Music volume",
            "windows_list": "Highlight windows",
            "outputs_list": "Finished clips",
            "offset_slider": "Crop shift",
            "zoom_slider": "Crop zoom",
            "vod_progress": "Clip processing progress",
            "cancel_button": "Cancel batch",
            "z_spin": "Live spike threshold",
            "live_log": "Live monitor log",
            "live_clips": "Live clips",
            "live_progress": "Live clip progress",
        }
        for attr, name in names.items():
            widget = getattr(self, attr, None)
            if widget is not None:
                widget.setAccessibleName(name)

    # ------------------------------------------------------------ navigation

    def _on_nav_changed(self, row: int) -> None:
        """Sidebar selection switches the stacked page."""
        if row >= 0:
            self.pages.setCurrentIndex(row)

    def _show_page(self, index: int) -> None:
        """Switch page (and sidebar selection) programmatically."""
        self.pages.setCurrentIndex(index)
        self.nav_list.setCurrentRow(index)

    # ------------------------------------------------------------ settings

    @staticmethod
    def _set_combo(combo, value) -> None:
        """Select a combo item by its stored value, ignoring display text."""
        index = combo.findData(value)
        if index >= 0:
            combo.setCurrentIndex(index)

    def _load_settings(self) -> None:
        self.out_edit.setText(self.settings.value(
            "output_folder", os.path.join(os.path.expanduser("~"), "ShortsClips")))
        self._set_combo(self.model_combo, self.settings.value("model", "tiny"))
        self._set_combo(self.caption_combo,
                        self.settings.value("caption_style", "hormozi"))
        self._set_combo(self.device_combo, self.settings.value("device", "auto"))
        self._set_combo(self.performance_combo,
                        self.settings.value("performance_mode", "auto"))
        self._set_combo(self.aspect_combo,
                        self.settings.value("aspect", "vertical"))
        self._set_combo(self.language_combo,
                        self.settings.value("caption_language", None))
        self._set_combo(self.effects_combo,
                        self.settings.value("effects", "none"))
        try:
            self.duration_spin.setValue(int(round(
                highlights.clamp_clip_len(
                    self.settings.value("clip_duration", 40)))))
        except (TypeError, ValueError):
            self.duration_spin.setValue(40)
        self.music_edit.setText(self.settings.value("music_path", ""))
        try:
            self.music_volume_spin.setValue(
                float(self.settings.value("music_volume", 0.25)))
        except (TypeError, ValueError):
            self.music_volume_spin.setValue(0.25)
        self.z_spin.setValue(float(self.settings.value("z_threshold", 2.5)))
        # Custom caption values (only used when style is "custom").
        self._custom_primary = str(self.settings.value(
            "caption_custom_primary", "#FFFFFF"))
        self._custom_highlight = str(self.settings.value(
            "caption_custom_highlight", "#FFFF00"))
        self._custom_outline = str(self.settings.value(
            "caption_custom_outline", "#000000"))
        self.custom_font_combo.setCurrentFont(QFont(str(self.settings.value(
            "caption_custom_font", "Arial"))))
        try:
            self.custom_size_spin.setValue(
                int(self.settings.value("caption_custom_size", 64)))
        except (TypeError, ValueError):
            self.custom_size_spin.setValue(64)
        try:
            self.custom_outline_spin.setValue(
                int(self.settings.value("caption_custom_outline_width", 4)))
        except (TypeError, ValueError):
            self.custom_outline_spin.setValue(4)
        try:
            self.custom_blur_spin.setValue(
                float(self.settings.value("caption_custom_blur", 0.0)))
        except (TypeError, ValueError):
            self.custom_blur_spin.setValue(0.0)
        self._set_colour_button(self.custom_primary_button,
                                self._custom_primary)
        self._set_colour_button(self.custom_highlight_button,
                                self._custom_highlight)
        self._set_colour_button(self.custom_outline_button,
                                self._custom_outline)
        self._on_caption_style_changed()
        _sync_cards(self.effects_card_buttons,
                    self.effects_combo.currentData())
        self._refresh_page_details()

    def _save_settings(self) -> None:
        self.settings.setValue("output_folder", self.out_edit.text())
        self.settings.setValue("model", self.model_combo.currentData())
        self.settings.setValue("caption_style",
                               self.caption_combo.currentData())
        self.settings.setValue("device", self.device_combo.currentData())
        self.settings.setValue("performance_mode", self.performance_combo.currentData())
        self.settings.setValue("aspect", self.aspect_combo.currentData())
        self.settings.setValue("caption_language",
                               self.language_combo.currentData())
        self.settings.setValue("effects", self.effects_combo.currentData())
        self.settings.setValue("clip_duration", self.duration_spin.value())
        self.settings.setValue("music_path", self.music_edit.text().strip())
        self.settings.setValue("music_volume",
                               self.music_volume_spin.value())
        self.settings.setValue("z_threshold", self.z_spin.value())
        self.settings.setValue("caption_custom_font",
                               self.custom_font_combo.currentFont().family())
        self.settings.setValue("caption_custom_size",
                               self.custom_size_spin.value())
        self.settings.setValue("caption_custom_primary",
                               self._custom_primary)
        self.settings.setValue("caption_custom_highlight",
                               self._custom_highlight)
        self.settings.setValue("caption_custom_outline",
                               self._custom_outline)
        self.settings.setValue("caption_custom_outline_width",
                               self.custom_outline_spin.value())
        self.settings.setValue("caption_custom_blur",
                               self.custom_blur_spin.value())
        self.settings.sync()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt naming
        self._save_settings()
        self.preview.stop()
        self._stop_live(abort=True)
        # Wait for every background worker (device detection,
        # silent update checks, probe/clip jobs) before the
        # window is destroyed: destroying a running QThread
        # aborts the process. If a job outlasts the timeout,
        # keep the window open instead of crashing.
        if not self._wait_for_workers():
            self.statusBar().showMessage(
                "Still working in the background — "
                "close again when it finishes.")
            event.ignore()
            return
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        super().closeEvent(event)

    # ------------------------------------------------------------ detect

    def _on_detect(self) -> None:
        # Re-entry guard: Detect is disabled while a probe runs, and
        # the URL field stays enabled, so Enter (or a dropped file)
        # during a probe would otherwise start a second ProbeWorker.
        if not self.detect_button.isEnabled():
            return
        url = self.url_edit.text().strip()
        if not url:
            QMessageBox.warning(self, "No URL", "Paste a video URL first.")
            return
        self.detect_button.setEnabled(False)
        # Show skeleton UI instantly: clear old results and show placeholder state
        self.windows_list.clear()
        self._refresh_windows_empty_state()
        self.process_button.setEnabled(False)
        self.auto_button.setEnabled(False)
        self.vod_progress.setVisible(True)
        self.vod_progress.setValue(0)
        self._set_info("Analyzing video…")
        self.statusBar().showMessage("Analyzing video…")
        self._current_url = url
        worker = ProbeWorker(url)
        worker.finished_info.connect(self._on_detected)
        worker.failed.connect(self._on_detect_failed)
        worker.finished.connect(lambda: self._workers.remove(worker))
        self._workers.append(worker)
        worker.start()

    def _on_detected(self, info) -> None:
        self.detect_button.setEnabled(True)
        kind = "LIVE" if info.is_live else "Pre-Recorded"
        heat = f", heatmap {len(info.heatmap)} points" if info.has_heatmap else ", no heatmap"
        dur = _fmt(info.duration) if info.duration else "live"
        self._set_info(f"{info.title or '(no title)'} — {kind}, {dur}{heat}")
        if info.is_live:
            self.live_button.setEnabled(True)
            self._show_page(1)
            self.statusBar().showMessage("Live stream detected. Start Monitoring when ready.")
        else:
            self._load_windows()

    def _on_detect_failed(self, message: str) -> None:
        self.detect_button.setEnabled(True)
        self._set_info(f"Could not detect: {message}")
        self.statusBar().showMessage("Detection failed.")

    def _load_windows(self) -> None:
        self.statusBar().showMessage("Finding highlight windows ...")
        worker = ClipsWorker(self._current_url, top_n=5,
                             clip_len=float(self.duration_spin.value()))
        worker.finished_windows.connect(self._on_windows)
        worker.failed.connect(self._on_detect_failed)
        worker.finished.connect(lambda: self._workers.remove(worker))
        self._workers.append(worker)
        worker.start()

    def _refresh_windows_empty_state(self) -> None:
        label = getattr(self, "windows_empty_label", None)
        if label is not None:
            label.setVisible(self.windows_list.count() == 0)

    def _on_windows(self, windows: list) -> None:
        self._windows = windows
        self.windows_list.clear()
        for i, w in enumerate(windows, 1):
            item = QListWidgetItem(
                f"#{i}  {_fmt(w.start)} - {_fmt(w.end)}  "
                f"peak {_fmt(w.peak_time)}  score {w.score:.2f}  [{w.source}]")
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            self.windows_list.addItem(item)
        self._refresh_windows_empty_state()
        self.process_button.setEnabled(bool(windows))
        self.auto_button.setEnabled(bool(windows))
        self.statusBar().showMessage(f"{len(windows)} highlight windows found.")
        if windows and hasattr(self, "wizard_stack"):
            self._wizard_go(1)
        # Detect ran no transcription, so the backend line resolves
        # the current Device setting (never a stale earlier run).
        self._update_active_backend(from_run=False)

    # ------------------------------------------------------------ Pre-Recorded process

    def _on_process_selected(self) -> None:
        selected = [self._windows[i] for i in range(self.windows_list.count())
                    if self.windows_list.item(i).checkState() == Qt.CheckState.Checked]
        if not selected:
            QMessageBox.warning(self, "Nothing Selected", "Tick at least one window.")
            return
        self._start_processing(selected)

    def _on_auto_top3(self) -> None:
        """One-click Pre-Recorded auto-clip: process the top 3 highlight
        windows, no ticking needed. Fewer than 3 windows just means
        fewer clips."""
        if not self._windows:
            QMessageBox.warning(self, "No Windows",
                                "Detect a pre-recorded video first to find highlight windows.")
            return
        self._start_processing(list(self._windows[:3]))

    def _start_processing(self, windows: list,
                          out_path: str | None = None,
                          keyframes: list | None = None,
                          manual_layout: dict | None = None) -> None:
        out_dir = self.out_edit.text().strip()
        os.makedirs(out_dir, exist_ok=True)
        self.process_button.setEnabled(False)
        self.auto_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self._cancel_requested = False
        self._cancelled_clips = 0
        self.vod_progress.setVisible(True)
        self.vod_progress.setValue(0)
        self._pending = list(windows)
        self._total_clips = len(windows)
        self._done_clips = 0
        self._failed_clips = 0
        self._saved_clips = 0
        # Review re-render: the one clip writes to this path instead
        # of a stamp-named file.
        self._run_out_path = out_path
        # Keyframes for this run (a re-render's); None = whole-clip
        # Shift/Zoom only.
        self._run_keyframes = list(keyframes) if keyframes else None
        # Manual layout for this run (a re-render's); None =
        # auto-framing/keyframes as usual.
        self._run_manual_layout = manual_layout
        self._process_next()

    def _on_cancel_batch(self) -> None:
        """Cancel the VOD batch: drop queued clips and ask the
        running clip to stop at its next progress step. Finished
        clips stay; the summary says what was cancelled."""
        dropped = len(self._pending)
        self._pending = []
        self._cancel_requested = True
        self._cancelled_clips += dropped
        self.cancel_button.setEnabled(False)
        if self._current_vod_worker is not None:
            self._current_vod_worker.cancel()
            self.statusBar().showMessage(
                "Cancelling — the current clip stops at its next step…")
        else:
            self._process_next()

    def _on_clip_cancelled(self) -> None:
        self._done_clips += 1
        self._cancelled_clips += 1
        self._current_vod_worker = None
        self._process_next()

    def _process_next(self) -> None:
        if not self._pending:
            self.process_button.setEnabled(True)
            self.auto_button.setEnabled(True)
            self.cancel_button.setEnabled(False)
            self._current_vod_worker = None
            self.vod_progress.setVisible(False)
            # A re-render's shift/zoom and keyframes apply to that
            # run only.
            self._reframe_offset = 0.0
            self._reframe_zoom = 1.0
            self._run_keyframes = None
            self._run_manual_layout = None
            summary = (f"Finished: {getattr(self, '_saved_clips', 0)} "
                       f"saved, {self._failed_clips} failed.")
            if self._cancelled_clips:
                summary += f" {self._cancelled_clips} cancelled."
            self.statusBar().showMessage(summary)
            return
        window = self._pending.pop(0)
        if self._run_out_path:
            out_path = self._run_out_path
            self._run_out_path = None
        else:
            stamp = _fmt(window.start).replace(":", "-")
            out_path = _unused_output_path(os.path.join(
                self.out_edit.text().strip(), f"clip-{stamp}.mp4"))
        self.vod_progress.setValue(0)
        music_path = self.music_edit.text().strip() or None
        self._current_job = {
            "source": self._current_url,
            "start": window.start, "end": window.end,
            "model": self.model_combo.currentData(),
            "caption_style": self.caption_combo.currentData(),
            "caption_custom": self._custom_caption_dict(),
            "device": self.device_combo.currentData(),
            "performance_mode": self.performance_combo.currentData(),
            "aspect": self.aspect_combo.currentData(),
            "caption_language": self.language_combo.currentData(),
            "effects": self.effects_combo.currentData(),
            "music_path": music_path,
            "music_volume": self.music_volume_spin.value(),
        }
        worker = VodClipWorker(self._current_url, window.start, window.end,
                               out_path, model=self.model_combo.currentData(),
                               caption_style=self.caption_combo.currentData(),
                               caption_custom=self._custom_caption_dict(),
                               device=self.device_combo.currentData(),
                               performance_mode=self.performance_combo.currentData(),
                               aspect=self.aspect_combo.currentData(),
                               caption_language=self.language_combo.currentData(),
                               effects=self.effects_combo.currentData(),
                               music_path=music_path,
                               music_volume=self.music_volume_spin.value(),
                               framing_offset=self._reframe_offset,
                               framing_zoom=self._reframe_zoom,
                               framing_keyframes=self._run_keyframes,
                               manual_layout=self._run_manual_layout)
        worker.progress.connect(self.statusBar().showMessage)
        worker.progress_pct.connect(self._on_clip_progress)
        worker.finished_file.connect(self._on_clip_done)
        worker.failed.connect(self._on_clip_failed)
        worker.cancelled.connect(self._on_clip_cancelled)
        self._current_vod_worker = worker
        worker.finished.connect(lambda: self._workers.remove(worker))
        self._workers.append(worker)
        worker.start()

    def _on_clip_progress(self, pct: int, label: str) -> None:
        """Per-clip progress: the bar shows the current clip's % and the
        status bar names the clip and the stage."""
        self.vod_progress.setValue(max(0, min(100, pct)))
        self.statusBar().showMessage(
            f"Clip {self._done_clips + 1} of {self._total_clips} — "
            f"{max(0, min(100, pct))}% {label}")

    def _on_clip_done(self, path: str) -> None:
        self._current_vod_worker = None
        self.outputs_list.addItem(path)
        if self._current_job is not None:
            # Remember where this clip came from so the review step
            # can re-render it with adjusted framing.
            self._clip_sources[path] = dict(self._current_job)
        self._done_clips += 1
        self._saved_clips = getattr(self, "_saved_clips", 0) + 1
        # The clip's transcription resolved the real backend.
        self._update_active_backend()
        self._process_next()

    def _on_clip_failed(self, message: str) -> None:
        self._current_vod_worker = None
        QMessageBox.warning(self, "Clip Failed", message)
        self._done_clips += 1
        self._failed_clips += 1
        # The clip may have failed after transcription, in which
        # case last_resolved_device() is already set — show what
        # it actually ran on, like _on_clip_done does.
        self._update_active_backend()
        self._process_next()

    def _on_open_output(self, item: QListWidgetItem) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(item.text()))

    # ------------------------------------------------------------ upload

    def _on_upload(self) -> None:
        """Pick a local video file instead of pasting a link."""
        path, _selected = QFileDialog.getOpenFileName(
            self, "Upload video file", "",
            "Video files (*.mp4 *.mov *.mkv *.webm *.avi *.m4v);;"
            "All files (*)")
        if not path:
            return  # cancelled
        self.url_edit.setText(path)
        self._on_detect()

    # ------------------------------------------------------------ review

    def _on_output_selected(self, item) -> None:
        """Load a finished clip into the review preview. The
        Re-render button only enables for VOD clips, whose source
        section can be cut again. Keyframes belong to the selected
        clip, so switching clips clears them."""
        self._keyframes = []
        if item is None:
            self.preview.clear()
            self.reframe_button.setEnabled(False)
            self.thumbnail_button.setEnabled(False)
            self.extract_audio_button.setEnabled(False)
            self.manual_frames.set_can_apply(False)
            self._update_keyframe_ui()
            return
        path = item.text()
        if not path or not os.path.isfile(path):
            self.preview.clear()
            self.reframe_button.setEnabled(False)
            self.thumbnail_button.setEnabled(False)
            self.extract_audio_button.setEnabled(False)
            self.manual_frames.set_can_apply(False)
            self._update_keyframe_ui()
            return
        self.thumbnail_button.setEnabled(True)
        self.extract_audio_button.setEnabled(True)
        self.preview.load(path)
        job = self._clip_sources.get(path)
        can_reframe = bool(job) and job.get(
            "reframe", True) and "start" in job
        self.reframe_button.setEnabled(can_reframe)
        self.manual_frames.set_can_apply(can_reframe)
        self._update_keyframe_ui()

    def _on_reframe(self, manual: bool = False) -> None:
        """Cut the selected clip again with the review sliders'
        shift/zoom -- or, when ``manual`` (or the manual-frames
        editor is switched on), with the hand-placed video +
        webcam layout instead. The new clip lands beside the old
        one, with '-reframed' in its name."""
        item = self.outputs_list.currentItem()
        if item is None:
            return
        if self._pending:
            QMessageBox.information(
                self, "Already processing",
                "Wait for the current run to finish, then re-render.")
            return
        job = self._clip_sources.get(item.text())
        if not job or "start" not in job:
            QMessageBox.warning(
                self, "Cannot reframe",
                "This clip has no source section to cut again "
                "(live clips cannot be reframed).")
            return
        window = highlights.ClipWindow(
            start=job["start"], end=job["end"],
            peak_time=job["start"] + (job["end"] - job["start"]) / 2,
            score=1.0, source="reframe")
        self._reframe_offset = self.offset_slider.value() / 100.0
        self._reframe_zoom = self.zoom_slider.value() / 100.0
        # The re-rendered clip gets its own name, next to the old one.
        stem, suffix = os.path.splitext(item.text())
        if stem.endswith("-reframed"):
            base = stem
        else:
            base = stem + "-reframed"
        out_path = _unused_output_path(base + suffix)
        self._current_url = job["source"]
        layout = self.manual_frames.layout()
        manual_layout = layout.to_dict() \
            if (manual or layout.enabled) else None
        self._start_processing([window], out_path=out_path,
                               keyframes=self._keyframes or None,
                               manual_layout=manual_layout)

    # ------------------------------------------------------------ custom captions

    def _custom_caption_dict(self) -> dict | None:
        """Custom caption values from the Style panel, or None when
        a preset is selected (presets ignore it)."""
        if self.caption_combo.currentData() != "custom":
            return None
        return {
            "font": self.custom_font_combo.currentFont().family(),
            "size": self.custom_size_spin.value(),
            "primary": self._custom_primary,
            "highlight": self._custom_highlight,
            "outline": self._custom_outline,
            "outline_width": self.custom_outline_spin.value(),
            "shadow": 0,
            "blur": self.custom_blur_spin.value(),
        }

    def _on_caption_style_changed(self) -> None:
        """Show the custom controls only for the Custom style."""
        self.caption_custom_panel.setVisible(
            self.caption_combo.currentData() == "custom")
        if hasattr(self, "caption_card_buttons"):
            _sync_cards(self.caption_card_buttons,
                        self.caption_combo.currentData())
        self._refresh_page_details()

    def _set_colour_button(self, button, hex_colour: str) -> None:
        """Paint a colour swatch on a button: its background is the
        colour, its text stays readable on it."""
        button.setStyleSheet(
            f"background: {hex_colour}; "
            f"color: {_contrasting_text(hex_colour)};")
        button.setToolTip(f"Click to pick — currently {hex_colour}.")

    def _on_pick_colour(self, which: str) -> None:
        """Colour picker for one custom-caption colour."""
        current = getattr(self, f"_custom_{which}")
        colour = QColorDialog.getColor(QColor(current), self,
                                       f"Pick {which} colour")
        if not colour.isValid():
            return  # cancelled
        hex_colour = colour.name().upper()
        setattr(self, f"_custom_{which}", hex_colour)
        button = {"primary": self.custom_primary_button,
                  "highlight": self.custom_highlight_button,
                  "outline": self.custom_outline_button}[which]
        self._set_colour_button(button, hex_colour)
        self._save_settings()

    # ------------------------------------------------------------ keyframes

    def _slider_framing(self) -> tuple[float, float]:
        """Whole-clip framing from the Shift/Zoom sliders."""
        return (self.offset_slider.value() / 100.0,
                self.zoom_slider.value() / 100.0)

    def _on_add_keyframe(self) -> None:
        """Set a keyframe at the playhead from the Shift/Zoom
        sliders (dragging at nearly the same time moves it)."""
        t = self.preview.position_s
        offset, zoom = self._slider_framing()
        editor = self.keyframe_timeline
        self._keyframes = upsert_keyframe(
            self._keyframes, t, offset, zoom,
            y=editor.y_spin.value() / 100.0,
            easing=editor.mode_combo.currentData(),
            hold=editor.hold_spin.value())
        self._update_keyframe_ui()
        self.statusBar().showMessage(
            f"Keyframe {len(self._keyframes)} set at {t:.1f}s "
            f"(shift {offset:+.0%}, zoom {zoom:.0%}).")

    def _on_preview_drag(self, dx_frac: float) -> None:
        """Drag the video right to pan the crop left (and vice
        versa); the keyframe lands at the playhead, starting from
        the framing already in effect there."""
        t = self.preview.position_s
        slider_offset, slider_zoom = self._slider_framing()
        base_offset, base_y, base_zoom = interpolate_framing(
            self._keyframes, t, slider_offset, slider_zoom)
        new_offset = max(-1.0, min(1.0, base_offset - dx_frac))
        editor = self.keyframe_timeline
        self._keyframes = upsert_keyframe(
            self._keyframes, t, new_offset, base_zoom, y=base_y,
            easing=editor.mode_combo.currentData(),
            hold=editor.hold_spin.value())
        self._update_keyframe_ui()
        self.statusBar().showMessage(
            f"Keyframe {len(self._keyframes)} set at {t:.1f}s "
            f"(shift {new_offset:+.0%}).")

    def _on_clear_keyframes(self) -> None:
        self._keyframes = []
        self._update_keyframe_ui()
        self.statusBar().showMessage(
            "Keyframes cleared — framing follows Shift/Zoom.")

    def _update_keyframe_ui(self) -> None:
        """Markers on the seek strip, the label, and the button
        states for the current keyframe list."""
        self.preview.set_keyframes(self._keyframes)
        count = len(self._keyframes)
        if count:
            times = ", ".join(f"{kf[0]:.1f}s" for kf in self._keyframes)
            noun = "keyframe" if count == 1 else "keyframes"
            self.keyframe_label.setText(f"{count} {noun}: {times}")
        else:
            self.keyframe_label.setText(
                "No keyframes — framing follows Shift/Zoom.")
        can_reframe = self.reframe_button.isEnabled()
        self.add_keyframe_button.setEnabled(can_reframe)
        self.clear_keyframes_button.setEnabled(bool(count) and can_reframe)
        timeline = getattr(self, "keyframe_timeline", None)
        if timeline is not None:
            duration = self.preview.duration_s or float(
                self.duration_spin.value())
            timeline.set_max_time(max(10.0, duration))
            offset, zoom = self._slider_framing()
            timeline.default_offset = offset
            timeline.default_zoom = zoom
            timeline.set_keyframes(
                [KeyframePoint.from_tuple(kf)
                 for kf in self._keyframes])

    # ------------------------------------------------------------ music

    def _on_browse_music(self) -> None:
        path, _selected = QFileDialog.getOpenFileName(
            self, "Pick background music", "",
            "Audio files (*.mp3 *.wav *.m4a *.flac *.ogg);;"
            "All files (*)")
        if path:
            self.music_edit.setText(path)
            self._save_settings()

    def _on_clear_music(self) -> None:
        self.music_edit.clear()
        self._save_settings()

    # ------------------------------------------------------------ live

    @staticmethod
    def _z_level_text(value: float) -> str:
        """Plain-language level for a spike threshold value."""
        if value < 2.0:
            return "Low"
        if value <= 3.0:
            return "Medium"
        return "High"

    def _on_z_changed(self, value: float) -> None:
        self.z_level_label.setText(self._z_level_text(value))
        self._refresh_page_details()

    def _on_live_toggle(self) -> None:
        if self._live_worker is not None:
            self._stop_live()
            return
        out_dir = self.out_edit.text().strip()
        os.makedirs(out_dir, exist_ok=True)
        self._live_worker = LiveWorker(self._current_url, out_dir,
                                       z_threshold=self.z_spin.value(),
                                       model=self.model_combo.currentData(),
                                       caption_style=self.caption_combo.currentData(),
                                       caption_custom=self._custom_caption_dict(),
                                       performance_mode=self.performance_combo.currentData(),
                                       device=self.device_combo.currentData(),
                                       aspect=self.aspect_combo.currentData(),
                                       caption_language=self.language_combo.currentData(),
                                       effects=self.effects_combo.currentData(),
                                       music_path=self.music_edit.text().strip() or None,
                                       music_volume=self.music_volume_spin.value(),
                                       clip_len=float(self.duration_spin.value()))
        self._live_worker.event.connect(self._on_live_event)
        self._live_worker.failed.connect(self._on_live_failed)
        self._live_worker.stopped.connect(self._on_live_stopped)
        self._live_worker.start()
        self.live_button.setObjectName("danger")
        _repolish(self.live_button)
        self.live_button.setText("Stop Monitoring")
        self.live_log.appendPlainText("Monitoring started.")
        self.statusBar().showMessage("Monitoring live chat ...")

    def _on_live_event(self, event: dict) -> None:
        if event["type"] == "spike":
            self.live_log.appendPlainText(
                f"SPIKE {event['time']}  z={event['z']:.1f}  "
                f"{event['count']} msgs/10s")
        elif event["type"] == "status":
            self.live_log.appendPlainText(event["text"])
        elif event["type"] == "progress":
            pct = max(0, min(100, int(event["pct"])))
            self.live_progress.setVisible(True)
            self.live_progress.setValue(pct)
            self.statusBar().showMessage(
                f"Processing live clip — {pct}% {event['label']}")
        elif event["type"] == "clip":
            self.live_clips.addItem(event["path"])
            self.outputs_list.addItem(event["path"])
            # Live clips have no re-cuttable source (the raw segment
            # is consumed by processing), so review cannot re-render
            # them — only preview and open.
            self._clip_sources[event["path"]] = {"reframe": False}
            self.live_progress.setVisible(False)
            self.live_progress.setValue(0)
            self.live_log.appendPlainText(f"Saved {event['path']}")
            # The clip's transcription resolved the real backend.
            self._update_active_backend()

    def _on_live_failed(self, message: str) -> None:
        self.live_log.appendPlainText(f"Monitor failed: {message}")

    def _on_live_stopped(self) -> None:
        self._live_worker = None
        self._hotkey_manager.set_toggle_state(False)
        self.live_button.setEnabled(True)
        self.live_button.setObjectName("accent")
        _repolish(self.live_button)
        self.live_button.setText("Start Monitoring")
        self.live_log.appendPlainText("Monitoring stopped.")
        self.statusBar().showMessage("Ready.")

    def _stop_live(self, abort: bool = False) -> None:
        """Stop Monitoring. Normally the worker is left running until it
        has finished the clips already cut (the ``stopped`` signal then
        resets the button). On window close (``abort``) unfinished clips
        are saved raw and the thread is waited for, never destroyed
        while still running."""
        worker = self._live_worker
        if worker is None:
            return
        worker.stop(abort_processing=abort)
        if abort:
            if not worker.wait(15000):
                worker.terminate()
                worker.wait(2000)
            self._live_worker = None
        else:
            self.live_button.setEnabled(False)
            self.live_button.setText("Finishing Clips ...")

    # ------------------------------------------------------------ presets

    def _refresh_preset_combo(self) -> None:
        """Platform presets first, then built-in and user presets."""
        current = self.preset_combo.currentData() \
            if hasattr(self, "preset_combo") else None
        if not hasattr(self, "preset_combo"):
            self.preset_combo = QComboBox()
        self.preset_combo.clear()
        for platform in platform_presets.PLATFORMS:
            spec = platform_presets.PlatformPresetManager \
                .get_platform_spec(platform)
            self.preset_combo.addItem(spec["name"], platform)
        for preset in presets.PresetManager.list_presets():
            if preset["name"] in platform_presets.PLATFORMS:
                continue
            self.preset_combo.addItem(
                preset["title"], f"preset:{preset['name']}")
        if current:
            self._set_combo(self.preset_combo, current)

    def _apply_preset_values(self, values: dict) -> None:
        self._set_combo(self.performance_combo,
                        values.get("performance_mode")
                        or values.get("performance"))
        self._set_combo(self.caption_combo, values.get("caption_style"))
        effects = values.get("effects")
        if isinstance(effects, (list, tuple)):
            effects = effects[0] if effects else "none"
        self._set_combo(self.effects_combo, effects or "none")
        self._set_combo(self.aspect_combo, values.get("aspect"))
        self._set_combo(self.device_combo, values.get("device"))
        if values.get("music_volume") is not None:
            self.music_volume_spin.setValue(float(values["music_volume"]))
        duration = values.get("clip_duration", values.get("duration_hint"))
        if duration is not None:
            self.duration_spin.setValue(int(round(
                highlights.clamp_clip_len(duration))))
        self._on_caption_style_changed()
        self._save_settings()

    def _on_apply_preset(self) -> None:
        choice = self.preset_combo.currentData() or ""
        if choice.startswith("preset:"):
            values = presets.PresetManager.load_preset(choice[7:])
            label = self.preset_combo.currentText()
        else:
            values = platform_presets.apply_platform_preset(
                choice, "", "")
            label = self.preset_combo.currentText()
        if not values:
            QMessageBox.warning(self, "Preset not found",
                                "That preset could not be loaded.")
            return
        self._apply_preset_values(values)
        self.statusBar().showMessage(
            f"Preset applied: {label}. Detect again to re-pick "
            f"windows at the new clip length.")

    def _on_save_preset(self) -> None:
        name = self.preset_name_edit.text().strip()
        if not name:
            QMessageBox.warning(self, "Name the preset",
                                "Type a name for your preset first.")
            return
        ok = presets.PresetManager.save_preset(
            name,
            performance=self.performance_combo.currentData(),
            caption_style=self.caption_combo.currentData(),
            effects=self.effects_combo.currentData(),
            music=None,
            music_volume=self.music_volume_spin.value(),
            music_has_voice=True,
            aspect=self.aspect_combo.currentData(),
            device=self.device_combo.currentData(),
            framing_offset=self._slider_framing()[0],
            framing_zoom=self._slider_framing()[1],
            clip_duration=self.duration_spin.value())
        if not ok:
            QMessageBox.warning(
                self, "Could not save preset",
                "Use letters, numbers, spaces, - or _ (max 64 "
                "characters), and not a built-in preset name.")
            return
        self._refresh_preset_combo()
        self._set_combo(self.preset_combo, f"preset:{name}")
        self.preset_name_edit.clear()
        self.statusBar().showMessage(f"Preset saved: {name}.")

    # ------------------------------------------------------------ review extras

    def _on_preview_frame(self, image) -> None:
        """Feed the playing clip's frame to the keyframe editor's
        live preview panel, beside the controls."""
        timeline = getattr(self, "keyframe_timeline", None)
        if timeline is not None:
            timeline.set_preview_frame(image)
        manual = getattr(self, "manual_frames", None)
        if manual is not None:
            manual.set_frame_image(image)

    def _sync_preview_aspect(self) -> None:
        aspect = {"vertical": 9 / 16, "square": 1.0,
                  "landscape": 16 / 9}.get(
                      self.aspect_combo.currentData(), 9 / 16)
        timeline = getattr(self, "keyframe_timeline", None)
        if timeline is not None:
            timeline.set_preview_aspect(aspect)
        manual = getattr(self, "manual_frames", None)
        if manual is not None:
            manual.set_aspect(aspect)

    def _on_timeline_keyframes(self, points) -> None:
        self._keyframes = sorted(p.as_tuple() for p in points)
        self._update_keyframe_ui()

    def _on_apply_keyframes(self) -> None:
        """Editor Apply: re-render with the keyframe set."""
        if self.reframe_button.isEnabled():
            self._on_reframe()
        else:
            self.statusBar().showMessage(
                "Select a finished VOD clip first, then apply "
                "keyframes to re-render it.")

    def _on_apply_manual_frames(self) -> None:
        """Manual-frames Apply: re-render with the hand-placed
        video + webcam layout."""
        if self.reframe_button.isEnabled():
            self._on_reframe(manual=True)
        else:
            self.statusBar().showMessage(
                "Select a finished VOD clip first, then apply "
                "manual frames to re-render it.")

    def _selected_clip_path(self) -> str | None:
        item = self.outputs_list.currentItem()
        if item is None or not os.path.isfile(item.text()):
            QMessageBox.warning(self, "No clip selected",
                                "Select a finished clip first.")
            return None
        return item.text()

    def _run_review_task(self, fn, done_message) -> None:
        worker = TaskWorker(fn)
        worker.finished_result.connect(
            lambda result: self.statusBar().showMessage(
                done_message(result)))
        worker.failed.connect(
            lambda message: QMessageBox.warning(
                self, "Could not finish", message))
        worker.finished.connect(lambda: self._workers.remove(worker))
        self._workers.append(worker)
        worker.start()

    def _on_save_thumbnail(self) -> None:
        path = self._selected_clip_path()
        if not path:
            return
        position = self.preview.position_s or None
        self.statusBar().showMessage("Saving thumbnail…")
        self._run_review_task(
            lambda: thumbnail.generate_thumbnail(
                path, time_sec=position),
            lambda thumb: f"Thumbnail saved: {thumb}")

    def _on_extract_audio(self) -> None:
        path = self._selected_clip_path()
        if not path:
            return
        self.statusBar().showMessage("Extracting audio…")
        self._run_review_task(
            lambda: audio_separation.extract_clip_audio(path),
            lambda result: ("Audio extracted beside the clip: "
                            + ", ".join(
                                os.path.basename(v)
                                for v in result.values() if v)))

    # ------------------------------------------------------------ hotkey

    def _on_hotkey_toggle(self, start: bool) -> None:
        """Ctrl+Alt+M: toggle live monitoring when a live stream
        is detected (or already monitoring)."""
        if self._live_worker is not None:
            if not start:
                self._stop_live()
            return
        if start and self.live_button.isEnabled():
            self._show_page(1)
            self._on_live_toggle()
        elif start:
            self._hotkey_manager.set_toggle_state(False)
            self.statusBar().showMessage(
                "Detect a live stream first, then Ctrl+Alt+M "
                "starts monitoring.")

    # ------------------------------------------------------------ misc

    def _on_browse_out(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Output folder",
                                                  self.out_edit.text())
        if folder:
            self.out_edit.setText(folder)
            self._save_settings()

    # ------------------------------------------------------------ save location

    def _on_save_to(self) -> None:
        """Pick the folder the next run's clips go to. The choice is
        saved as the output folder, so it sticks for later runs."""
        folder = QFileDialog.getExistingDirectory(
            self, "Save clips to", self.out_edit.text())
        if not folder:
            return  # cancelled: nothing changes
        self.out_edit.setText(folder)
        self._save_settings()
        self.statusBar().showMessage(f"Clips will be saved to {folder}")

    # ------------------------------------------------------------ updates

    def _silent_update_checks(self) -> None:
        """One silent background check for yt-dlp and Cut2Clip
        updates. Only pops up when a newer version is found.
        yt-dlp updates directly from PyPI (verified wheel into
        the user data dir), so a new yt-dlp never waits for a
        Cut2Clip release; "Later" is remembered per version."""
        if not self.isVisible():
            return
        self._on_ytdlp_check(silent=True)
        self._on_app_check(silent=True)

    def _refresh_ytdlp_label(self) -> None:
        version = updates.installed_ytdlp_version()
        self.ytdlp_label.setText(
            f"yt-dlp: {version}" if version else "yt-dlp: not installed")

    # --- Device & GPU ---

    def _wait_for_workers(self, timeout_ms: int = 30000) -> bool:
        """Wait for all tracked background QThreads to finish.

        Covers the silent yt-dlp/app update-check workers (the
        residual close-while-checking abort risk in v1.0.5) as
        well as probe/clip/download jobs. Returns False if any
        worker is still running after the timeout."""
        import time as _time
        deadline = _time.monotonic() + timeout_ms / 1000.0
        workers = list(getattr(self, "_workers", []))
        device = getattr(self, "_device_worker", None)
        if device is not None and device not in workers:
            workers.append(device)
        for worker in workers:
            if worker is None or not worker.isRunning():
                continue
            remaining = int((deadline - _time.monotonic()) * 1000)
            if remaining <= 0 or not worker.wait(remaining):
                return False
        return True

    def _wait_for_device_worker(self, timeout_ms: int = 30000) -> bool:
        """Wait for the DeviceDetectWorker to finish, if one is
        still running. Returns True when no detection is running.

        Destroying a running QThread aborts the process
        ("QThread: Destroyed while thread is still running") —
        that is what killed the frozen exe's smoke test, which
        exits right after building the window while detection
        (torch/onnxruntime imports, nvidia-smi) is still in
        flight, and it can hit a real user who closes the window
        just after launch too. The wait returns as soon as the
        thread finishes (normally well under a second); the
        timeout only caps a stuck detection so closing can never
        hang forever. There is nothing to quit: the worker has
        no event loop, its run() just detects and returns."""
        worker = getattr(self, "_device_worker", None)
        if worker is None or not worker.isRunning():
            return True
        return worker.wait(timeout_ms)

    def _start_device_detection(self, force: bool = False) -> None:
        """Detect CPU/GPU/CUDA on a worker thread so the window
        opens promptly: detection imports torch and can run
        nvidia-smi twice (5 s timeout each), which stalls window
        construction for seconds on a PC with torch installed.
        The labels read "Detecting…" until it finishes, and the
        Refresh button is disabled while a detection is running.
        A detection already in flight is not started twice."""
        if (self._device_worker is not None
                and self._device_worker.isRunning()):
            return
        self.device_cpu_label.setText("CPU: Detecting…")
        self.device_gpu_label.setText("GPU: Detecting…")
        self.device_cuda_label.setText("CUDA: Detecting…")
        self.device_refresh_button.setEnabled(False)
        worker = DeviceDetectWorker(force=force)
        worker.finished_info.connect(self._on_device_detected)
        worker.finished.connect(lambda: self._workers.remove(worker))
        worker.finished.connect(
            lambda: self.device_refresh_button.setEnabled(True))
        self._workers.append(worker)
        self._device_worker = worker
        worker.start()

    def _on_device_detected(self, info) -> None:
        """Fill the Device & GPU lines once detection finishes
        (the worker already cached the result)."""
        self._refresh_device_labels()
        self._update_device_warning()

    def _refresh_device_labels(self) -> None:
        """Fill the Detected CPU / GPU / CUDA lines from the cached
        detection (no subprocess runs here: detection happens on
        the DeviceDetectWorker, or not at all when uncached)."""
        info = device_info.get_info()
        self.device_cpu_label.setText(f"CPU: {info.cpu_display}")
        self.device_gpu_label.setText(f"GPU: {info.gpu_display}")
        self.device_cuda_label.setText(f"CUDA: {info.cuda_display}")

    def _on_device_refresh(self) -> None:
        """Re-detect the hardware on a worker thread and update
        the Detected lines and the warning when it finishes."""
        self._start_device_detection(force=True)

    def _update_device_warning(self) -> None:
        """Show the fallback warning only when the picked Device
        mode cannot be honoured — CUDA picked, but no CUDA GPU
        was found, or ctranslate2 reports no usable CUDA device
        (so transcription would fall back to CPU). Auto falls
        back to CPU by design, so it never warns. While a
        detection is still running (or has not run yet) there is
        nothing to judge yet: the warning is re-evaluated when
        it finishes."""
        if (not device_info.is_cached()
                or (self._device_worker is not None
                    and self._device_worker.isRunning())):
            self.device_warning_label.setVisible(False)
            return
        if self.device_combo.currentData() == "cuda":
            backend, reason = device_info.resolve_device("cuda")
            if backend != "cuda":
                self.device_warning_label.setText(reason)
                self.device_warning_label.setVisible(True)
                return
        self.device_warning_label.setVisible(False)

    def _update_active_backend(self, from_run: bool = True) -> None:
        """Show what the last run actually used. After a clip
        finishes (``from_run``), prefer what transcribe_words()
        really resolved to; after Detect — no transcription has
        run yet — resolve the current Device setting instead, so
        a stale record from an earlier run is never shown. When
        detection has not finished yet there is nothing to
        resolve from: leave the line alone rather than
        triggering a slow synchronous detection on the GUI
        thread (it updates on the next Detect or finished clip,
        by which time detection is done)."""
        if not device_info.is_cached():
            return
        if from_run:
            resolved = captions.last_resolved_device()
            if resolved is not None:
                backend = resolved.get("device") or "cpu"
                self.device_active_label.setText(
                    "Active backend: "
                    + device_info.active_backend_text(backend))
                return
        backend, _reason = device_info.resolve_device(
            self.device_combo.currentData())
        self.device_active_label.setText(
            "Active backend: " + device_info.active_backend_text(backend))

    # --- yt-dlp ---

    def _on_ytdlp_check(self, silent: bool = False) -> None:
        self.ytdlp_check_button.setEnabled(False)
        if not silent:
            self.statusBar().showMessage("Checking for yt-dlp updates…")
        worker = YtDlpCheckWorker()
        worker.result.connect(
            lambda res: self._on_ytdlp_check_result(res, silent=silent))
        worker.finished.connect(lambda: self._workers.remove(worker))
        self._workers.append(worker)
        worker.start()

    def _on_ytdlp_check_result(self, result: dict,
                               silent: bool = False) -> None:
        self.ytdlp_check_button.setEnabled(True)
        installed = result.get("installed")
        latest = result.get("latest")
        if installed:
            self._refresh_ytdlp_label()
        if latest is None:
            # No network (or PyPI unreachable): silent checks stay
            # silent; a manual check gets a status-bar note only.
            if not silent:
                self.statusBar().showMessage(
                    "Could not reach PyPI to check yt-dlp.")
            return
        if installed is None or updates.is_newer(latest, installed):
            self._ytdlp_latest = latest
            self.ytdlp_update_button.setEnabled(True)
            have = installed or "not installed"
            self.statusBar().showMessage(
                f"yt-dlp {latest} is available (you have {have}).")
            if silent and self._ytdlp_dismissed_version() == latest:
                # The user already said "Later" to this exact
                # version; do not pop it again on launch. The
                # Update button and status line above still show
                # it, a manual check still pops, and a newer
                # yt-dlp than the dismissed one pops again.
                return
            self._offer_ytdlp_update(latest, have)
        else:
            self._ytdlp_latest = None
            self.ytdlp_update_button.setEnabled(False)
            if not silent:
                self.statusBar().showMessage(
                    f"yt-dlp is up to date ({installed}).")

    def _ytdlp_dismissed_version(self) -> str:
        """The yt-dlp version whose update popup was dismissed
        with "Later" ("" when none was)."""
        return str(self.settings.value(_YTDLP_DISMISSED_KEY, "",
                                       type=str) or "")

    def _remember_ytdlp_dismissal(self, latest: str) -> None:
        self.settings.setValue(_YTDLP_DISMISSED_KEY, latest)
        self.settings.sync()

    def _offer_ytdlp_update(self, latest: str, installed: str) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("yt-dlp update available")
        box.setText(f"yt-dlp {latest} is available (you have {installed}).")
        box.setInformativeText("Update now?")
        update_btn = box.addButton("Update now", QMessageBox.AcceptRole)
        box.addButton("Later", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is update_btn:
            self._on_ytdlp_update()
        else:
            # "Later" (or closing the dialog): remember it for
            # this version so the silent launch check does not
            # pop the same dialog every time.
            self._remember_ytdlp_dismissal(latest)

    def _on_ytdlp_update(self) -> None:
        # Frozen app: verified wheel straight from PyPI into the
        # user data dir. Source run: pip. Either way the worker
        # reports MB progress and the result here.
        self.ytdlp_update_button.setEnabled(False)
        self.statusBar().showMessage("Updating yt-dlp…")
        worker = YtDlpUpdateWorker()
        worker.progress.connect(self._on_ytdlp_update_progress)
        worker.finished_update.connect(self._on_ytdlp_updated)
        worker.finished.connect(lambda: self._workers.remove(worker))
        self._workers.append(worker)
        worker.start()

    def _on_ytdlp_update_progress(self, pct: int, label: str) -> None:
        if label == "Installing…":
            self.statusBar().showMessage("Installing yt-dlp…")
        elif pct:
            self.statusBar().showMessage(
                f"Downloading yt-dlp update — {pct}% ({label})")
        else:
            self.statusBar().showMessage(
                f"Downloading yt-dlp update ({label})")

    def _on_ytdlp_updated(self, ok: bool, message: str) -> None:
        self._refresh_ytdlp_label()
        if ok:
            self._ytdlp_latest = None
            self.ytdlp_update_button.setEnabled(False)
            # The dismissed version is installed now; forget the
            # dismissal so a future version is judged fresh.
            self.settings.remove(_YTDLP_DISMISSED_KEY)
            self.settings.sync()
            new = updates.installed_ytdlp_version()
            self.statusBar().showMessage(
                f"yt-dlp updated to {new}." if new else "yt-dlp updated.")
        else:
            self.ytdlp_update_button.setEnabled(True)
            QMessageBox.warning(self, "yt-dlp update failed", message)

    # --- Cut2Clip ---

    def _on_app_check(self, silent: bool = False) -> None:
        self.app_check_button.setEnabled(False)
        if not silent:
            self.statusBar().showMessage("Checking for Cut2Clip updates…")
        worker = AppUpdateCheckWorker(__version__)
        worker.result.connect(
            lambda res: self._on_app_check_result(res, silent=silent))
        worker.finished.connect(lambda: self._workers.remove(worker))
        self._workers.append(worker)
        worker.start()

    def _on_app_check_result(self, result: dict,
                             silent: bool = False) -> None:
        self.app_check_button.setEnabled(True)
        if result.get("error"):
            if not silent:
                # A manual "Check for updates" must answer with a
                # dialog, not only a status-bar line that is easy
                # to miss. The silent launch check stays silent.
                self.statusBar().showMessage(
                    "Could not check for updates (no network?).")
                QMessageBox.warning(
                    self, "Could not check for updates",
                    "Cut2Clip could not check for updates. Check "
                    "your internet connection and try again.")
            return
        if result.get("available"):
            version = result["version"]
            self.app_version_label.setText(
                f"Cut2Clip v{__version__} — v{version} available")
            self.statusBar().showMessage(f"Cut2Clip v{version} is available.")
            self._offer_app_update(result)
        elif not silent:
            self.app_version_label.setText(
                f"Cut2Clip v{__version__} — up to date")
            self.statusBar().showMessage("Cut2Clip is up to date.")
            QMessageBox.information(
                self, "Cut2Clip is up to date",
                f"You are running the latest version "
                f"(v{__version__}).")

    def _offer_app_update(self, result: dict) -> None:
        notes = (result.get("notes") or "").strip()
        if len(notes) > 500:
            notes = notes[:500] + "…"
        box = QMessageBox(self)
        box.setWindowTitle("Cut2Clip update available")
        box.setText(f"Cut2Clip v{result['version']} is available "
                    f"(you have v{__version__}).")
        box.setInformativeText(notes or "See the release notes on GitHub.")
        download_btn = box.addButton("Download & Install",
                                     QMessageBox.AcceptRole)
        box.addButton("Later", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is download_btn:
            self._download_app_update(result)

    def _download_app_update(self, result: dict) -> None:
        asset_name = updates.installer_asset_name(result["version"])
        url = (result.get("assets") or {}).get(asset_name)
        if not url:
            QMessageBox.warning(
                self, "Installer not found",
                f"The release has no {asset_name} installer to download.")
            return
        folder = QStandardPaths.writableLocation(
            QStandardPaths.DownloadLocation) or os.path.join(
                os.path.expanduser("~"), "Downloads")
        os.makedirs(folder, exist_ok=True)
        dest = os.path.join(folder, asset_name)
        self.statusBar().showMessage(f"Downloading {asset_name}…")
        worker = AppDownloadWorker(
            url, dest,
            expected_sha256=(result.get("asset_digests") or {}).get(
                asset_name),
            expected_size=(result.get("asset_sizes") or {}).get(
                asset_name))
        worker.progress.connect(self._on_app_download_progress)
        worker.finished_file.connect(self._on_app_downloaded)
        worker.failed.connect(self._on_app_download_failed)
        worker.finished.connect(lambda: self._workers.remove(worker))
        self._workers.append(worker)
        worker.start()

    def _on_app_download_progress(self, pct: int, label: str) -> None:
        self.statusBar().showMessage(
            f"Downloading Cut2Clip update — {pct}% ({label})")

    def _on_app_downloaded(self, path: str) -> None:
        self.statusBar().showMessage(
            f"Downloaded {os.path.basename(path)}.")
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        QMessageBox.information(
            self, "Installer downloaded",
            "The installer is in your Downloads folder.\n\n"
            "Close Cut2Clip, then run the installer to upgrade.")

    def _on_app_download_failed(self, message: str) -> None:
        QMessageBox.warning(self, "Download failed", message)
        self.statusBar().showMessage("Cut2Clip update download failed.")
