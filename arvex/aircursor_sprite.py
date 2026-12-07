# Air cursor sprites: each frame drawn with numpy as premultiplied BGRA, and the monitor scale to use.
# Part of arvex/aircursor.py (#1728).

from __future__ import annotations

import numpy as np

from .aircursor_look import AIR_CURSOR, DEFAULT_SCALE, EASE_STEPS, FADE_STEPS, MIX_STEPS, SCALES, Frame, Look

# ---- sprites (numpy, premultiplied BGRA) ----

def _rgb(hex_colour: str) -> tuple[float, float, float]:
    h = hex_colour.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]


def _cover(signed_distance: np.ndarray) -> np.ndarray:
    """Anti-aliased coverage of a shape from its signed distance in pixels (negative is inside)."""
    return np.clip(0.5 - signed_distance, 0.0, 1.0)


def _over(canvas: np.ndarray, rgb: tuple[float, float, float], alpha: np.ndarray) -> None:
    """Paint a colour with per-pixel alpha over a premultiplied float RGBA canvas, in place."""
    keep = 1.0 - alpha
    for i in range(3):
        canvas[..., i] = rgb[i] * alpha + canvas[..., i] * keep
    canvas[..., 3] = alpha + canvas[..., 3] * keep


def _disc(r: np.ndarray, radius: float) -> np.ndarray:
    return _cover(r - radius)


def _annulus(r: np.ndarray, radius: float, width: float) -> np.ndarray:
    return _cover(np.abs(r - radius) - width / 2)


def render_sprite(frame: Frame, scale: float = DEFAULT_SCALE) -> np.ndarray:
    """The sprite for a frame: a (size, size, 4) uint8 BGRA array, premultiplied, centre on the hotspot."""
    if frame.look is Look.HIDDEN:
        raise ValueError("HIDDEN has no sprite: the window is destroyed")
    size = round(AIR_CURSOR["sprite_px"] * scale)
    if frame.from_look is not None and frame.mix:
        a, b = _paint(Frame(frame.from_look), size, scale), _paint(Frame(frame.look), size, scale)
        painted = a + (b - a) * (frame.mix / MIX_STEPS)
    else:
        painted = _paint(frame, size, scale)
    return (np.clip(painted[..., [2, 1, 0, 3]], 0.0, 1.0) * 255 + 0.5).astype(np.uint8)


def _paint(frame: Frame, size: int, scale: float) -> np.ndarray:
    """Float premultiplied RGBA in 0..1 for one look."""
    t = AIR_CURSOR
    centre = size / 2
    ys, xs = np.mgrid[0:size, 0:size].astype(np.float32)
    r = np.hypot(xs + 0.5 - centre, ys + 0.5 - centre)
    angle = np.degrees(np.arctan2(ys + 0.5 - centre, xs + 0.5 - centre)) % 360
    canvas = np.zeros((size, size, 4), dtype=np.float32)
    holo, hot, grey = _rgb(t["holo"]), _rgb(t["hot"]), _rgb(t["paused"])
    dark = _rgb("#{:02x}{:02x}{:02x}".format(*t["outline_rgba"][:3]))
    dark_a = t["outline_rgba"][3]
    out_px = t["outline_px"] * scale

    def sc(v: float) -> float:
        return v * scale

    if frame.look is Look.PAUSED:
        radius, stroke = sc(t["core_r"]), sc(t["paused_stroke"])
        _over(canvas, dark, _annulus(r, radius, stroke + 2 * out_px) * dark_a)
        _over(canvas, grey, _annulus(r, radius, stroke) * t["paused_alpha"])
        return canvas

    glow = np.where(r < sc(t["glow_r"]), np.exp(-(r / sc(t["glow_sigma"])) ** 2 / 2), 0.0)
    glow = glow * np.clip(sc(t["glow_r"]) - r, 0.0, 1.0)  # no hard edge at the glow radius
    _over(canvas, holo, glow * t["glow_alpha"])

    ring_alpha, ring_r, ring_w, core_r, fill = 0.0, 0.0, sc(t["ring_w"]), sc(t["core_r"]), 0.0
    if frame.look is Look.PINCH:
        wave = 0.5 - 0.5 * np.cos(2 * np.pi * frame.pulse / t["pulse_frames"])
        ring_r, ring_alpha, core_r = sc(t["ring_r"] + t["ring_pulse_px"] * wave), t["ring_alpha"], sc(t["core_r_pinch"])
    elif frame.look is Look.GRAB:
        eased = t["ring_r"] + (t["grab_ring_r"] - t["ring_r"]) * frame.ease / EASE_STEPS
        ring_r, ring_alpha, core_r = sc(eased), 1.0, sc(t["core_r_pinch"])
        ring_w, fill = sc(t["grab_ring_w"]), t["grab_fill_alpha"]
    elif frame.fade:
        p = frame.fade / FADE_STEPS
        ring_r = sc(t["ring_r"] + (t["release_ring_r_end"] - t["ring_r"]) * p)
        ring_alpha = t["ring_alpha"] * (1 - p)
        core_r = sc(t["core_r_pinch"] + (t["core_r"] - t["core_r_pinch"]) * p)
    if ring_alpha > 0:
        if fill:
            _over(canvas, holo, _disc(r, ring_r) * fill)
        shape = _annulus(r, ring_r, ring_w)
        under = _annulus(r, ring_r, ring_w + 2 * out_px)
        if frame.right and frame.look is not Look.GRAB:  # right click: four 60 degree dashes, 30 degree gaps
            dash, gap = t["ring_right_dash_deg"]
            on = ((angle + gap / 2) % (dash + gap)) < dash
            shape, under = shape * on, under * on
        _over(canvas, dark, under * dark_a)
        _over(canvas, holo, shape * ring_alpha)
    _over(canvas, dark, _annulus(r, core_r + out_px / 2, out_px) * dark_a)
    _over(canvas, holo, _disc(r, core_r))
    _over(canvas, hot, _disc(r, sc(t["hot_r"])))
    return canvas


def sprite_bytes(frame: Frame, scale: float = DEFAULT_SCALE) -> bytes:
    return render_sprite(frame, scale).tobytes()


def nearest_scale(dpi: int) -> float:
    """The cached sprite scale closest to a monitor's DPI (96 is 100%)."""
    want = dpi / 96
    return min(SCALES, key=lambda s: abs(s - want))
