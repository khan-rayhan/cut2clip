"""Manual reframing keyframes.

A keyframe is a ``(time_s, offset_frac, zoom)`` point in
clip-relative seconds: at that moment in the clip the crop
should sit at ``offset_frac`` (fraction of the crop width,
-1..1) and ``zoom`` (>= 1). The re-render interpolates linearly
between keyframes, so the framing moves smoothly instead of
jumping. With no keyframes the whole clip uses the Shift/Zoom
slider values; those values also anchor the start (t=0), so a
clip with one keyframe eases from the slider framing into the
keyframe framing instead of starting at the keyframe value.
"""

from __future__ import annotations

# (time in seconds, horizontal offset as a fraction of the crop
# width, zoom factor)
Keyframe = tuple[float, float, float]


def clamp_offset(offset: float) -> float:
    """Offset lives in -1..1 (a full crop width either way)."""
    return max(-1.0, min(1.0, float(offset)))


def clamp_zoom(zoom: float) -> float:
    """Zoom never goes below 1 (no zooming out past the crop)."""
    return max(1.0, float(zoom))


def interpolate_keyframes(keyframes, t: float,
                          default_offset: float = 0.0,
                          default_zoom: float = 1.0):
    """Effective (offset, zoom) at clip time ``t``.

    The slider values anchor t=0; between keyframes the values
    interpolate linearly; after the last keyframe its values hold.
    """
    points = sorted(keyframes)
    if not points:
        return default_offset, default_zoom
    # A keyframe at (or before) t=0 replaces the slider anchor.
    early = [p for p in points if p[0] <= 0.0]
    if early:
        points = [early[-1]] + [p for p in points if p[0] > 0.0]
    else:
        points = [(0.0, default_offset, default_zoom)] + points
    if t <= points[0][0]:
        return points[0][1], points[0][2]
    for i in range(len(points) - 1):
        t0, o0, z0 = points[i]
        t1, o1, z1 = points[i + 1]
        if t0 <= t <= t1:
            frac = 0.0 if t1 == t0 else (t - t0) / (t1 - t0)
            return o0 + frac * (o1 - o0), z0 + frac * (z1 - z0)
    return points[-1][1], points[-1][2]


def upsert_keyframe(keyframes, time: float, offset: float,
                    zoom: float, merge_within: float = 0.5):
    """Insert a keyframe, replacing any existing one within
    ``merge_within`` seconds (dragging at nearly the same time
    moves the keyframe instead of stacking two). Returns a new
    sorted list; the input is left untouched."""
    time = max(0.0, float(time))
    new_point = (round(time, 2), clamp_offset(offset), clamp_zoom(zoom))
    out = [kf for kf in keyframes
           if abs(kf[0] - new_point[0]) > merge_within]
    out.append(new_point)
    return sorted(out)
