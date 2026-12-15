"""Manual reframing keyframes.

A keyframe is ``(time_s, offset_frac, zoom)`` in clip-relative
seconds, optionally extended to ``(time_s, offset_frac, zoom,
y_frac, easing, hold_s)``:

- ``offset_frac`` / ``y_frac`` shift the crop horizontally /
  vertically as a fraction of the crop size (-1..1).
- ``zoom`` is the zoom factor (>= 1).
- ``easing`` shapes the move *into* this keyframe: ``linear``,
  ``smooth``, ``ease-in``, ``ease-out`` or ``ease-in-out``.
- ``hold_s`` keeps this keyframe's framing frozen for that many
  seconds before the move to the next keyframe starts.

Legacy 3-tuples keep working everywhere; ``normalize_keyframe``
fills the extended defaults. With no keyframes the whole clip
uses the Shift/Zoom slider values; those values also anchor the
start (t=0), so a clip with one keyframe moves from the slider
framing into the keyframe framing instead of starting at it.
"""

from __future__ import annotations

# (time, x offset, zoom) legacy, or the extended 6-tuple above.
Keyframe = tuple

EASING_MODES = ("linear", "smooth", "ease-in", "ease-out",
                "ease-in-out")
EASING_LABELS = {
    "linear": "Linear",
    "smooth": "Smooth",
    "ease-in": "Ease in",
    "ease-out": "Ease out",
    "ease-in-out": "Ease in-out",
}


def clamp_offset(offset: float) -> float:
    """Offset lives in -1..1 (a full crop size either way)."""
    return max(-1.0, min(1.0, float(offset)))


def clamp_zoom(zoom: float) -> float:
    """Zoom never goes below 1 (no zooming out past the crop)."""
    return max(1.0, float(zoom))


def clamp_easing(easing) -> str:
    mode = str(easing or "linear").strip().lower().replace("_", "-")
    return mode if mode in EASING_MODES else "linear"


def clamp_hold(hold) -> float:
    return max(0.0, min(30.0, float(hold or 0.0)))


def normalize_keyframe(keyframe) -> tuple:
    """Any accepted keyframe shape as the extended 6-tuple
    ``(time, x, zoom, y, easing, hold)``, clamped."""
    values = tuple(keyframe)
    time = max(0.0, float(values[0]))
    offset = clamp_offset(values[1]) if len(values) > 1 else 0.0
    zoom = clamp_zoom(values[2]) if len(values) > 2 else 1.0
    y = clamp_offset(values[3]) if len(values) > 3 else 0.0
    easing = clamp_easing(values[4]) if len(values) > 4 else "linear"
    hold = clamp_hold(values[5]) if len(values) > 5 else 0.0
    return (round(time, 2), offset, zoom, y, easing, hold)


def ease_fraction(frac: float, mode: str = "linear") -> float:
    """Shape a 0..1 interpolation fraction by easing mode."""
    f = max(0.0, min(1.0, float(frac)))
    mode = clamp_easing(mode)
    if mode == "smooth":
        return f * f * (3.0 - 2.0 * f)
    if mode == "ease-in":
        return f * f
    if mode == "ease-out":
        return 1.0 - (1.0 - f) ** 2
    if mode == "ease-in-out":
        return 2.0 * f * f if f < 0.5 else 1.0 - ((-2.0 * f + 2.0) ** 2) / 2.0
    return f


def interpolate_framing(keyframes, t: float,
                        default_offset: float = 0.0,
                        default_zoom: float = 1.0,
                        default_y: float = 0.0):
    """Effective (x offset, y offset, zoom) at clip time ``t``.

    The slider values anchor t=0; each segment eases by the
    destination keyframe's mode, after the source keyframe's
    hold; after the last keyframe its values hold.
    """
    points = sorted((normalize_keyframe(kf) for kf in keyframes),
                    key=lambda kf: kf[0])
    if not points:
        return default_offset, default_y, default_zoom
    early = [p for p in points if p[0] <= 0.0]
    if early:
        points = [early[-1]] + [p for p in points if p[0] > 0.0]
    else:
        points = [(0.0, default_offset, default_zoom, default_y,
                   "linear", 0.0)] + points
    if t <= points[0][0]:
        p = points[0]
        return p[1], p[3], p[2]
    for i in range(len(points) - 1):
        t0, o0, z0, y0, _e0, hold0 = points[i]
        t1, o1, z1, y1, e1, _h1 = points[i + 1]
        if t0 <= t <= t1:
            move_start = min(t1, t0 + hold0)
            if t <= move_start:
                return o0, y0, z0
            frac = 1.0 if t1 == move_start else \
                (t - move_start) / (t1 - move_start)
            frac = ease_fraction(frac, e1)
            return (o0 + frac * (o1 - o0),
                    y0 + frac * (y1 - y0),
                    z0 + frac * (z1 - z0))
    p = points[-1]
    return p[1], p[3], p[2]


def interpolate_keyframes(keyframes, t: float,
                          default_offset: float = 0.0,
                          default_zoom: float = 1.0):
    """Effective (offset, zoom) at clip time ``t`` (legacy pair)."""
    offset, _y, zoom = interpolate_framing(
        keyframes, t, default_offset, default_zoom)
    return offset, zoom


def upsert_keyframe(keyframes, time: float, offset: float,
                    zoom: float, merge_within: float = 0.5,
                    y: float = 0.0, easing: str = "linear",
                    hold: float = 0.0):
    """Insert a keyframe, replacing any existing one within
    ``merge_within`` seconds (dragging at nearly the same time
    moves the keyframe instead of stacking two). Returns a new
    sorted list; the input is left untouched. Extended values
    are stored only when non-default, so plain Shift/Zoom
    keyframes stay legacy 3-tuples."""
    new_point = normalize_keyframe(
        (time, offset, zoom, y, easing, hold))
    if new_point[3] == 0.0 and new_point[4] == "linear" \
            and new_point[5] == 0.0:
        stored = new_point[:3]
    else:
        stored = new_point
    out = [kf for kf in keyframes
           if abs(kf[0] - new_point[0]) > merge_within]
    out.append(stored)
    return sorted(out, key=lambda kf: kf[0])
