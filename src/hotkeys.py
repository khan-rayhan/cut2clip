"""Hotkey support for Cut2Clip.

Ctrl+Alt+M toggles the live monitor. The GUI registers it as an
in-app shortcut (QShortcut), which needs no extra dependency and
no OS-level keyboard hook; ``HotkeyManager.trigger()`` is the one
toggle path both that shortcut and an optional global hook call.

A true global hotkey (works while Cut2Clip is not focused) needs
the third-party ``keyboard`` package and, on some systems, admin
rights, so it is opt-in only: pass ``global_hotkey=True`` and it
registers if the package happens to be installed. It is not a
Cut2Clip dependency.

Fixed from the 100-file zip version (2026-12-16): the toggle state
was never flipped, so the callback always received the same value.
"""

from __future__ import annotations

import logging
from typing import Callable, Optional

try:
    import keyboard  # type: ignore[import]

    _KEYBOARD_AVAILABLE = True
except Exception:  # pragma: no cover - optional dependency
    _KEYBOARD_AVAILABLE = False
    keyboard = None  # type: ignore[assignment]

_logger = logging.getLogger(__name__)

DEFAULT_HOTKEY = "ctrl+alt+m"


class HotkeyManager:
    """Tracks the toggle state and calls ``on_toggle(new_state)``."""

    def __init__(self, hotkey: str = DEFAULT_HOTKEY,
                 on_toggle: Optional[Callable[[bool], None]] = None,
                 global_hotkey: bool = False):
        self._hotkey = hotkey
        self._on_toggle = on_toggle
        self._state = False
        self._registered = False
        if global_hotkey:
            self._register_global()

    @property
    def hotkey(self) -> str:
        return self._hotkey

    @property
    def state(self) -> bool:
        return self._state

    @property
    def global_registered(self) -> bool:
        return self._registered

    def _register_global(self) -> None:
        if not _KEYBOARD_AVAILABLE or keyboard is None:
            _logger.warning(
                "Global hotkey requested but the `keyboard` package "
                "is not installed; the in-app shortcut still works.")
            return
        try:
            keyboard.add_hotkey(self._hotkey, self.trigger)
            self._registered = True
        except Exception as exc:  # pragma: no cover - OS dependent
            _logger.error("Failed to register hotkey %s: %s",
                          self._hotkey, exc)

    def trigger(self) -> bool:
        """Flip the toggle and notify. Returns the new state."""
        self._state = not self._state
        if self._on_toggle is not None:
            self._on_toggle(self._state)
        return self._state

    # Backwards-compatible name from the zip version.
    def _on_hotkey_pressed(self) -> None:
        self.trigger()

    def set_callback(self, on_toggle: Callable[[bool], None]) -> None:
        self._on_toggle = on_toggle

    def set_toggle_state(self, state: bool) -> None:
        """Sync the tracked state from the GUI (e.g. the monitor
        was started/stopped with the button instead)."""
        self._state = bool(state)

    def unregister(self) -> None:
        if self._registered and _KEYBOARD_AVAILABLE and keyboard is not None:
            try:
                keyboard.remove_hotkey(self._hotkey)
            except Exception as exc:  # pragma: no cover
                _logger.warning("Failed to unregister hotkey: %s", exc)
            self._registered = False


def register_hotkey(hotkey: str = DEFAULT_HOTKEY,
                    on_toggle: Optional[Callable[[bool], None]] = None,
                    global_hotkey: bool = False) -> HotkeyManager:
    return HotkeyManager(hotkey=hotkey, on_toggle=on_toggle,
                         global_hotkey=global_hotkey)
