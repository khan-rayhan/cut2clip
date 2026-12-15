"""Preset management for Cut2Clip configurations.

Named bundles of the Settings/Style choices (performance, caption
style, effects, aspect, device, music volume, clip duration) that
can be saved, listed, loaded and deleted. Built-in presets live in
``DEFAULT_PRESETS`` and need no files; user presets are JSON files
in the config directory (``$CUT2CLIP_CONFIG_DIR``, else
``$XDG_CONFIG_HOME/cut2clip`` or ``~/.config/cut2clip``).

Fixed from the 100-file zip version (2026-12-16): importing this
module no longer creates directories or writes files, default
presets are listed/loadable without pre-written files, preset
names cannot escape the config directory (``../evil``), and the
overwrite check compares names instead of dicts.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import sys

_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,63}$")


def config_dir() -> pathlib.Path:
    """The Cut2Clip config directory (not created until a save)."""
    override = os.environ.get("CUT2CLIP_CONFIG_DIR")
    if override:
        return pathlib.Path(override)
    base = pathlib.Path(
        os.environ.get("XDG_CONFIG_HOME", pathlib.Path.home() / ".config"))
    return base / "cut2clip"


def _valid_name(name) -> bool:
    return isinstance(name, str) and bool(_NAME_RE.match(name.strip()))


DEFAULT_PRESETS: dict[str, dict] = {
    "youtube-shorts": {
        "name": "YouTube Shorts",
        "description": "Optimized for YouTube Shorts vertical videos",
        "performance": "balanced", "caption_style": "hormozi",
        "effects": "none", "music": None, "music_volume": 0.25,
        "music_has_voice": True, "aspect": "vertical", "device": "auto",
        "framing_offset": 0.0, "framing_zoom": 1.0, "clip_duration": 40,
    },
    "twitter-clips": {
        "name": "Twitter Clips",
        "description": "Optimized for Twitter/X vertical videos",
        "performance": "lite", "caption_style": "tiktok",
        "effects": "glow", "music": None, "music_volume": 0.2,
        "music_has_voice": True, "aspect": "vertical", "device": "auto",
        "framing_offset": 0.0, "framing_zoom": 1.0, "clip_duration": 30,
    },
    "instagram-reels": {
        "name": "Instagram Reels",
        "description": "Optimized for Instagram Reels vertical videos",
        "performance": "lite", "caption_style": "karaoke",
        "effects": "cinematic", "music": None, "music_volume": 0.3,
        "music_has_voice": True, "aspect": "vertical", "device": "auto",
        "framing_offset": 0.0, "framing_zoom": 1.0, "clip_duration": 30,
    },
    "cinematic": {
        "name": "Cinematic",
        "description": "Cinematic look with grade, vignette, and grain",
        "performance": "fast", "caption_style": "hormozi",
        "effects": "cinematic", "music": None, "music_volume": 0.35,
        "music_has_voice": True, "aspect": "vertical", "device": "auto",
        "framing_offset": -0.1, "framing_zoom": 1.2, "clip_duration": 40,
    },
    "minimal": {
        "name": "Minimal",
        "description": "Fast processing with basic captions",
        "performance": "lite", "caption_style": "hormozi",
        "effects": "none", "music": None, "music_volume": 0.25,
        "music_has_voice": True, "aspect": "vertical", "device": "auto",
        "framing_offset": 0.0, "framing_zoom": 1.0, "clip_duration": 40,
    },
    "custom": {
        "name": "Custom",
        "description": "User-defined configuration",
        "performance": "balanced", "caption_style": "custom",
        "effects": "none", "music": None, "music_volume": 0.25,
        "music_has_voice": True, "aspect": "vertical", "device": "auto",
        "framing_offset": 0.0, "framing_zoom": 1.0, "clip_duration": 40,
    },
}

PRESET_YOUTUBE_SHORTS = "youtube-shorts"
PRESET_TWITTER_CLIP = "twitter-clips"
PRESET_INSTAGRAM_REEL = "instagram-reels"
PRESET_CINEMATIC = "cinematic"
PRESET_MINIMAL = "minimal"
PRESET_CUSTOM = "custom"


class PresetManager:
    """Manages saving, loading, and listing of presets."""

    @staticmethod
    def _preset_path(name: str) -> pathlib.Path | None:
        if not _valid_name(name):
            return None
        return config_dir() / f"{name.strip()}.json"

    @staticmethod
    def list_presets() -> list[dict]:
        """All presets: built-ins first, then user presets."""
        presets = [{
            "name": name,
            "title": cfg.get("name", name),
            "description": cfg.get("description", ""),
            "is_default": True,
        } for name, cfg in DEFAULT_PRESETS.items()]
        folder = config_dir()
        if folder.is_dir():
            for path in sorted(folder.glob("*.json")):
                if path.stem in DEFAULT_PRESETS:
                    continue
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, OSError):
                    continue
                presets.append({
                    "name": path.stem,
                    "title": data.get("name", path.stem),
                    "description": data.get("description", ""),
                    "is_default": False,
                })
        return presets

    @staticmethod
    def save_preset(name: str, performance: str, caption_style: str,
                    effects, music, music_volume: float,
                    music_has_voice: bool, aspect: str, device: str,
                    framing_offset: float, framing_zoom: float,
                    clip_duration: float = 40, description: str = "") -> bool:
        """Save a user preset. Built-in names and unsafe names are
        refused; saving over your own preset replaces it."""
        path = PresetManager._preset_path(name)
        if path is None or name.strip() in DEFAULT_PRESETS:
            return False
        data = {
            "name": name.strip(),
            "description": description or f"{name.strip()} preset for Cut2Clip",
            "performance": performance,
            "caption_style": caption_style,
            "effects": list(effects) if isinstance(effects, (list, tuple))
                       else effects,
            "music": music,
            "music_volume": music_volume,
            "music_has_voice": music_has_voice,
            "aspect": aspect,
            "device": device,
            "framing_offset": framing_offset,
            "framing_zoom": framing_zoom,
            "clip_duration": clip_duration,
        }
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data, indent=2, ensure_ascii=False),
                            encoding="utf-8")
            return True
        except (OSError, TypeError, ValueError) as exc:
            print(f"Warning: Could not save preset {name!r}: {exc}",
                  file=sys.stderr)
            return False

    @staticmethod
    def load_preset(name: str) -> dict | None:
        """A preset dict (built-in or user), or None if not found."""
        if not _valid_name(name):
            return None
        name = name.strip()
        path = PresetManager._preset_path(name)
        if path is not None and path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    merged = dict(DEFAULT_PRESETS["custom"])
                    merged.update(data)
                    return merged
            except (json.JSONDecodeError, OSError) as exc:
                print(f"Warning: Could not load preset {name!r}: {exc}",
                      file=sys.stderr)
        if name in DEFAULT_PRESETS:
            return dict(DEFAULT_PRESETS[name])
        return None

    @staticmethod
    def delete_preset(name: str) -> bool:
        """Delete a user preset; built-ins cannot be deleted."""
        if not _valid_name(name) or name.strip() in DEFAULT_PRESETS:
            return False
        path = PresetManager._preset_path(name)
        try:
            path.unlink()
            return True
        except OSError:
            return False
