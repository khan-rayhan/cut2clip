"""v2 media effects: FFmpeg filter presets for the single-encode pipeline.

Video effects are plain ffmpeg video filters, composed into the one
``-vf`` chain the reframe/caption encode already uses — no second
encode pass. Music is mixed in the same pass through a
filter_complex audio chain (see :func:`music_audio_chain`).

Glow is real, not faked: the music-video trick of blurring a copy
of the frame and screening it back over the original
(``split`` + ``boxblur`` + ``blend=all_mode=screen``).
"""

from __future__ import annotations

# Single-effect names the UI offers.
EFFECTS = ("vignette", "grade", "grain", "letterbox", "glow",
           "zoom_punch", "shake", "flash", "blur_bg")

# Preset name -> the effects it turns on. "cinematic" is the
# everything-on look; "none" is the default (no filters at all).
EFFECT_PRESETS: dict[str, list[str]] = {
    "none": [],
    "vignette": ["vignette"],
    "grade": ["grade"],
    "grain": ["grain"],
    "letterbox": ["letterbox"],
    "cinematic": ["grade", "vignette", "grain"],
    "glow": ["glow"],
    "zoom_punch": ["zoom_punch"],
    "shake": ["shake"],
    "flash": ["flash"],
    "blur_bg": ["blur_bg"],
}


def _bar_h(out_h: int) -> int:
    """Letterbox bar height: 120 px on a 1920-tall frame, scaled."""
    return max(40, int(round(out_h * 120 / 1920)))


def _filter_for(effect: str, out_w: int, out_h: int) -> str:
    if effect == "vignette":
        return "vignette"
    if effect == "grade":
        # A warm pop: a touch more saturation and contrast.
        return "eq=saturation=1.15:contrast=1.08:brightness=0.02"
    if effect == "grain":
        return "noise=alls=12:allf=t"
    if effect == "letterbox":
        bar = _bar_h(out_h)
        return (f"drawbox=x=0:y=0:w=iw:h={bar}:color=black:t=fill,"
                f"drawbox=x=0:y=ih-{bar}:w=iw:h={bar}:color=black:t=fill")
    if effect == "glow":
        return ("split=2[a][b],[a]boxblur=6:1[blur],"
                "[b][blur]blend=all_mode=screen:all_opacity=0.35")
    if effect == "zoom_punch":
        # Punch-in every 2 s, easing back out; crop then scale back
        # to the exact output size so dimensions never change.
        return (r"scale=w='iw*(1+0.10*exp(-4*mod(t\,2)))':"
                r"h='ih*(1+0.10*exp(-4*mod(t\,2)))':eval=frame,"
                f"crop={out_w}:{out_h}")
    if effect == "shake":
        return (r"crop=w=iw-24:h=ih-24:"
                r"x='12+10*sin(t*40)':y='12+10*cos(t*37)',"
                f"scale={out_w}:{out_h}")
    if effect == "flash":
        return r"eq=brightness='0.35*exp(-6*mod(t\,2))':eval=frame"
    if effect == "blur_bg":
        return ("split=2[a][b],[a]boxblur=24:2[bg],"
                "[b]scale=trunc(iw*0.88/2)*2:trunc(ih*0.88/2)*2[fg],"
                "[bg][fg]overlay=(W-w)/2:(H-h)/2")
    raise ValueError(f"Unknown effect {effect!r}; choose one of "
                     f"{', '.join(EFFECTS)}")


def video_filter(effects, out_w: int, out_h: int) -> str | None:
    """The ``-vf`` fragment for *effects* (a preset name or a list
    of effect names), or None when nothing is turned on. Unknown
    names raise ValueError."""
    if effects is None:
        return None
    if isinstance(effects, str):
        try:
            names = EFFECT_PRESETS[effects]
        except KeyError as exc:
            raise ValueError(
                f"Unknown effect preset {effects!r}; choose one of "
                f"{', '.join(EFFECT_PRESETS)}") from exc
    else:
        names = list(effects)
    parts = [_filter_for(name, out_w, out_h) for name in names]
    return ",".join(parts) if parts else None


def music_audio_chain(music_volume: float, has_voice: bool,
                      voice: str = "[1:a]", music: str = "[2:a]") -> str:
    """The filter_complex audio fragment mixing a music track under
    the clip's voice. ``voice`` is the clip's audio input label and
    ``music`` the music file's label (they differ between the
    reframe path, where the raw frames are input 0, and the
    caption-only burn, where the video is input 0); the mixed
    output is ``[aout]``. With a voice track, the music is ducked
    by a sidechain compressor keyed off the voice, so it drops
    under speech and comes back up in pauses. Without one, the
    music plays at the chosen volume on its own."""
    vol = max(0.0, min(1.0, float(music_volume)))
    if not has_voice:
        return f"{music}volume={vol}[aout]"
    return (
        f"{music}volume={vol}[m];"
        f"[m]{voice}sidechaincompress=threshold=0.04:ratio=6:"
        "attack=200:release=500[ducked];"
        f"{voice}[ducked]amix=inputs=2:duration=first:normalize=0[aout]"
    )
