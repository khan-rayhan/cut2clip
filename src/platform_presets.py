"""Platform-optimized presets for Cut2Clip.

Per-platform starting points (YouTube Shorts, Twitter/X, Instagram
Reels, TikTok): performance profile, caption style, effects,
aspect, music volume and a clip-duration hint inside the 10-120s
range the app supports. User overrides are JSON files under
``<config>/platforms/<platform>.json`` and merge over the defaults.

Fixed from the 100-file zip version (2026-12-16): it imported two
names that never existed in presets.py (``Preset``, ``ClipPreset``)
so the module could not import at all, forced CUDA/CPU device
choices that fight the Device setting, and returned a
``music_has_voice`` key ``process_clip`` does not accept.
"""

from __future__ import annotations

import json
import sys
from typing import Any

from .presets import config_dir

_PLATFORM_DEFAULTS: dict[str, dict[str, Any]] = {
    "youtube-shorts": {
        "name": "YouTube Shorts",
        "description": "Vertical 9:16 video with Hormozi captions, balanced performance",
        "performance": "balanced", "caption_style": "hormozi",
        "effects": "none", "music_volume": 0.25,
        "aspect": "vertical", "device": "auto",
        "framing_offset": 0.0, "framing_zoom": 1.0,
        "duration_hint": 40,
        "notes": "15-60s clips perform well on Shorts.",
    },
    "twitter-x": {
        "name": "Twitter / X Clips",
        "description": "Vertical 9:16 with TikTok-style captions, lite performance",
        "performance": "lite", "caption_style": "tiktok",
        "effects": "glow", "music_volume": 0.2,
        "aspect": "vertical", "device": "auto",
        "framing_offset": 0.0, "framing_zoom": 1.0,
        "duration_hint": 30,
        "notes": "Twitter videos under 30s get more replay.",
    },
    "instagram-reels": {
        "name": "Instagram Reels",
        "description": "Vertical 9:16 with Karaoke captions, cinematic effects",
        "performance": "lite", "caption_style": "karaoke",
        "effects": "cinematic", "music_volume": 0.3,
        "aspect": "vertical", "device": "auto",
        "framing_offset": -0.1, "framing_zoom": 1.15,
        "duration_hint": 30,
        "notes": "Instagram favors the first 3s.",
    },
    "tiktok": {
        "name": "TikTok",
        "description": "Vertical 9:16 max-energy, fast performance, karaoke captions",
        "performance": "fast", "caption_style": "karaoke",
        "effects": "glow", "music_volume": 0.35,
        "aspect": "vertical", "device": "auto",
        "framing_offset": -0.2, "framing_zoom": 1.3,
        "duration_hint": 30,
        "notes": "Fast profile for rapid turnaround.",
    },
}

PLATFORMS = tuple(_PLATFORM_DEFAULTS)


def _override_path(platform: str):
    return config_dir() / "platforms" / f"{platform}.json"


class PlatformPresetManager:
    """Platform specs with optional user overrides."""

    PLATFORM_TO_PRESET = {
        "youtube-shorts": "youtube-shorts",
        "twitter-x": "twitter-clips",
        "instagram-reels": "instagram-reels",
        "tiktok": "cinematic",
    }

    @staticmethod
    def get_platform_spec(platform: str) -> dict[str, Any]:
        if platform not in _PLATFORM_DEFAULTS:
            raise ValueError(f"Unknown platform {platform!r}")
        spec = dict(_PLATFORM_DEFAULTS[platform])
        path = _override_path(platform)
        if path.is_file():
            try:
                override = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(override, dict):
                    spec.update(override)
            except (json.JSONDecodeError, OSError) as exc:
                print(f"Warning: Could not load platform override "
                      f"{path}: {exc}", file=sys.stderr)
        return spec

    @staticmethod
    def save_platform_override(platform: str, name: str,
                               description: str, **kwargs: Any) -> bool:
        if platform not in _PLATFORM_DEFAULTS:
            return False
        path = _override_path(platform)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(
                {"name": name, "description": description, **kwargs},
                indent=2, ensure_ascii=False), encoding="utf-8")
            return True
        except OSError as exc:
            print(f"Warning: Could not save platform override {path}: "
                  f"{exc}", file=sys.stderr)
            return False

    @staticmethod
    def list_platform_overrides() -> list[dict]:
        folder = config_dir() / "platforms"
        overrides = []
        if folder.is_dir():
            for path in sorted(folder.glob("*.json")):
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, OSError):
                    continue
                if isinstance(data, dict):
                    overrides.append({"platform": path.stem, **data})
        return overrides

    @staticmethod
    def delete_platform_override(platform: str) -> bool:
        if platform not in _PLATFORM_DEFAULTS:
            return False
        try:
            _override_path(platform).unlink()
            return True
        except OSError:
            return False


def apply_platform_preset(platform: str, input_path: str, output_path: str,
                          **overrides: Any) -> dict:
    """Parameters for one clip from a platform preset.

    The dict carries ``input_path``/``output_path`` plus the
    ``process_clip`` options the preset sets and ``clip_duration``
    (the GUI's duration choice, clamped to 10-120s). Keyword
    overrides win over the preset.
    """
    spec = PlatformPresetManager.get_platform_spec(platform)
    duration = overrides.pop("clip_duration", None)
    if duration is None:
        duration = spec.get("duration_hint", 40)
    try:
        duration = max(10, min(120, int(round(float(duration)))))
    except (TypeError, ValueError):
        duration = 40
    params = {
        "input_path": input_path,
        "output_path": output_path,
        "performance_mode": spec.get("performance", "balanced"),
        "caption_style": spec.get("caption_style", "hormozi"),
        "effects": spec.get("effects", "none"),
        "music_path": None,
        "music_volume": spec.get("music_volume", 0.25),
        "aspect": spec.get("aspect", "vertical"),
        "device": spec.get("device", "auto"),
        "framing_offset": spec.get("framing_offset", 0.0),
        "framing_zoom": spec.get("framing_zoom", 1.0),
        "clip_duration": duration,
    }
    params.update(overrides)
    return params
