"""Desktop entry point: ``python -m src.gui_main``.

When frozen by PyInstaller the bundle folder holds ffmpeg, ffprobe
and the MediaPipe system libraries, so it goes first on PATH before
anything else runs. ``--smoke-test`` builds the main window
offscreen and exits 0; the packaging check runs exactly that.
"""

from __future__ import annotations

import os
import sys


def _prepend_bundle_dir() -> None:
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        os.environ["PATH"] = bundle + os.pathsep + os.environ.get("PATH", "")


def _set_app_user_model_id_early() -> None:
    """Windows taskbar identity, before Qt is even imported.

    SetCurrentProcessExplicitAppUserModelID only takes effect
    reliably when called before the first window (and ideally
    before the GUI toolkit loads); doing it after importing Qt
    widgets left the taskbar button grouped under a generic
    host icon on some machines. Keep the id in sync with
    ``window_chrome.APP_USER_MODEL_ID``.
    """
    if not sys.platform.startswith("win"):
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "RayhanKhan.Cut2Clip.1")
    except Exception:
        pass


def main(argv: list[str] | None = None) -> int:
    _set_app_user_model_id_early()
    _prepend_bundle_dir()
    # A directly-updated yt-dlp (user data dir) wins over the
    # bundled one; activate before anything imports yt_dlp.
    from src import updates
    updates.activate_ytdlp_override()
    from PySide6.QtWidgets import QApplication

    # Absolute import on purpose: when PyInstaller freezes this file
    # it runs as a top-level script with no parent package, so a
    # relative import (``from .gui...``) fails with "attempted
    # relative import with no known parent package".
    from src.gui.main_window import MainWindow
    from src.gui.theme import apply_theme
    from src.gui.window_chrome import app_icon, set_app_user_model_id

    # Stable taskbar identity before any window exists, so
    # Windows groups/pins Cut2Clip under its own icon.
    set_app_user_model_id()
    app = QApplication(list(argv or sys.argv))
    app.setApplicationName("Cut2Clip")
    app.setWindowIcon(app_icon())
    apply_theme(app)
    window = MainWindow()
    if "--smoke-test" in (argv or sys.argv):
        window.show()
        app.processEvents()
        # Detection runs on a worker thread (see MainWindow):
        # the process exits right after this, and destroying a
        # running QThread aborts it, so wait for the worker
        # first. Do NOT processEvents() again after the wait: if
        # detection took over 3 s, the silent update-check timer
        # (fired from showEvent) would be delivered and start
        # its own network workers — which would then be
        # destroyed while running, the same crash in a new
        # place. A queued finished signal for the (finished)
        # worker is dropped safely when the window is destroyed.
        window._wait_for_workers()
        print("Smoke test OK: main window built.")
        return 0
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
