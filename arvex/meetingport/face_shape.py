"""Look B's look-and-feel numbers (`TOKENS`), the desk face's head profile and the shape helpers (#1473).

Moved out of `face.py` (#1739), which imports them back.
"""

from __future__ import annotations

import numpy as np

# Look and feel. Names follow TOKENS in web/face.js; the values are the ui-designer's for the camera feed.
TOKENS = {
    "background": (6, 13, 30),  # = face.js TOKENS.background: never pure black, so the codec doesn't band
    "corner": (2, 6, 12),  # the vignette's colour at the corners
    "center": (0.5, 0.44),  # middle of the head, as fractions of width and height
    "head": 0.46,  # head height as a fraction of the frame height: the head fits Meet's square crop
    "fade": (0.80, 0.92),  # the shoulders fade out between these heights (Meet's name label sits bottom left)
    "color": (60, 175, 255),  # outline, face lines, plume and rings
    "outline": {"dots": 1500, "bright": 0.8},
    "fill": {"dots": 1800, "gap": 0.05, "alpha": 0.35},  # contour lines as dots, wider apart than the desk's
    "plume": {"dots": 700, "rise": 0.04, "fade": 1.2, "top": 0.06, "alpha": 0.6},  # rise: head units a second
    # spread: the glow's width as a share of radius; peak: its brightness at the middle at full breath
    "core": {"y": 0.15, "radius": 0.3, "spread": 0.28, "peak": 0.75, "color": (255, 120, 25), "hot": (255, 215, 120),
             "low": 0.6, "high": 0.85},
    "rings": {"count": 3, "first": 0.56, "gap": 0.115, "alpha": 0.3, "dots": 220},
    "breath": 4.0,  # seconds for one breath of the core and outline
    "outline_breath": 0.06,  # the outline brightens and dims this much with the breath
    "bloom": 0.45,  # = face.js TOKENS.bloom
    "bloom_gain": 6.0,  # the glow is drawn from a quarter-size copy, which spreads each dot thin
    "cap": 235,  # no channel at 255: values stuck there smear under compression
    "draws": 15,  # drawings a second; the camera runs at 30 fps, so each one is sent twice
    "slow_ms": 25.0,  # a frame slower than this, 30 times in a row, halves the dots (like QUALITY in face.js)
}

# The desk face's head profile (web/face.js HEAD): [height, half width] in head units, crown -0.5 to chin 0.5.
HEAD = np.array([
    [-0.5, 0], [-0.49, 0.07], [-0.475, 0.113], [-0.445, 0.166], [-0.41, 0.21], [-0.373, 0.255],
    [-0.337, 0.283], [-0.3, 0.304], [-0.25, 0.322], [-0.19, 0.338], [-0.12, 0.35], [-0.05, 0.358],
    [0.03, 0.366], [0.09, 0.37], [0.15, 0.363], [0.2, 0.344], [0.25, 0.323], [0.3, 0.3],
    [0.35, 0.272], [0.4, 0.235], [0.44, 0.195], [0.47, 0.147], [0.49, 0.088], [0.5, 0],
])
HEAD_TOP, CHIN = -0.5, 0.5
NECK_W = 0.24
BOTTOM = 1.1  # head units: below the bottom fade, so the shoulders run off into it


def head_half(y: np.ndarray) -> np.ndarray:
    """Half width of the head at height y (0 above the crown and below the chin)."""
    w = np.interp(y, HEAD[:, 0], HEAD[:, 1])
    return np.where((y <= HEAD_TOP) | (y >= CHIN), 0.0, w)


def figure_half(y: np.ndarray) -> np.ndarray:
    """Half width of the head, neck and shoulders, blended softly where the head meets the neck (face.js)."""
    a = head_half(y)
    b = NECK_W + 0.66 / (1 + np.exp(-(y - 0.8) / 0.055))
    m = np.maximum(a, b)
    k = 0.015
    soft = m + k * np.log(np.exp((a - m) / k) + np.exp((b - m) / k))
    return np.where(y < 0.2, a, soft)


def _smooth(e0: float, e1: float, x: np.ndarray) -> np.ndarray:
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def _box(img: np.ndarray, r: int) -> np.ndarray:
    """A box blur of radius r over the first two axes (edges held)."""
    for axis in (0, 1):
        pad = [(0, 0)] * img.ndim
        pad[axis] = (r + 1, r)
        c = np.cumsum(np.pad(img, pad, mode="edge"), axis=axis)
        n = img.shape[axis]
        hi = np.take(c, np.arange(2 * r + 1, 2 * r + 1 + n), axis=axis)
        lo = np.take(c, np.arange(0, n), axis=axis)
        img = (hi - lo) / (2 * r + 1)
    return img
