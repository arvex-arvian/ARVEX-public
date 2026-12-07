"""Look B for the meeting camera: ARVEX's particle face, drawn with numpy for a 16:9 frame (#1473).

The desk face (`web/face.js`) simplified so it survives a small, compressed and cropped Meet tile (ui-designer's
notes on #1473): a brighter outline, wider face lines, three rings, the orange core and a rising plume. No
landscape, veins, ripples or text (Meet mirrors the self-view). One calm "holding the seat" motion: the core and
outline breathe over 4 s and the plume drifts up, so the feed is never a still frame.

The face is drawn at half size and doubled, which keeps it to a few milliseconds a frame. The shape numbers are
the desk face's (`HEAD`, `NECK_W`, the contour-line bend), so the two read as the same figure. They and
`TOKENS` live in `face_shape.py` (#1739) and are imported back here.
"""

from __future__ import annotations

import logging
import math
import time

import numpy as np

from .face_shape import BOTTOM, CHIN, HEAD, HEAD_TOP, NECK_W, TOKENS, _box, _smooth, figure_half, head_half  # noqa: F401

log = logging.getLogger(__name__)


class FaceRenderer:
    """`frame(t)`: look B at `t` seconds, as an RGB uint8 frame of `height` x `width`. Breath is lowest at t=0."""

    def __init__(self, width: int = 1280, height: int = 720, clock=time.perf_counter) -> None:
        if width % 8 or height % 8:
            raise ValueError("width and height must be multiples of 8")
        self.width, self.height = width, height
        self.w, self.h = width // 2, height // 2  # drawn at half size, then doubled
        self.clock = clock
        self.keep = 1  # every n-th dot is drawn; 2 after the frames run slow
        self._slow = 0
        self._last: np.ndarray | None = None
        self._last_step = -1
        rng = np.random.default_rng(1337)  # the same figure on every start
        cx, cy = TOKENS["center"]
        self._cx, self._cy, self._s = cx * self.w, cy * self.h, TOKENS["head"] * self.h
        rows = np.arange(self.h, dtype=np.float32) / self.h
        lo, hi = TOKENS["fade"]
        self._row_fade = (1 - _smooth(lo, hi, rows)).astype(np.float32)[:, None]
        self._background = self._vignette()
        self._dots, self._group, self._alpha = self._static_dots(rng)
        plume = TOKENS["plume"]
        self._plume_x = rng.normal(0, 0.09, plume["dots"]).astype(np.float32)
        self._plume_phase = rng.random(plume["dots"]).astype(np.float32)
        self._plume_life = ((TOKENS["center"][1] - TOKENS["head"] / 2 - plume["top"]) / TOKENS["head"]) / plume["rise"]
        self._core = self._core_image()

    # -- built once

    def _vignette(self) -> np.ndarray:
        ys, xs = np.mgrid[0:self.h, 0:self.w].astype(np.float32)
        d = np.hypot((xs / self.w - 0.5) * 2, (ys / self.h - 0.5) * 2) / math.sqrt(2)
        k = _smooth(0.35, 1.0, d)[..., None]
        bg, corner = np.array(TOKENS["background"], np.float32), np.array(TOKENS["corner"], np.float32)
        return (bg * (1 - k) + corner * k).astype(np.float32)

    def _to_pixels(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        """Flat pixel indexes for head-unit points; -1 for points off the frame."""
        px = np.round(self._cx + x * self._s).astype(np.int64)
        py = np.round(self._cy + y * self._s).astype(np.int64)
        inside = (px >= 0) & (px < self.w) & (py >= 0) & (py < self.h)
        return np.where(inside, py * self.w + px, -1)

    def _static_dots(self, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Outline (group 0), face lines (group 1) and rings (group 2), as pixel indexes with their alpha."""
        xs, ys, groups, alphas = [], [], [], []

        # Outline: dots spread evenly along each side, top of the head to below the fade.
        y = np.linspace(HEAD_TOP, BOTTOM, 2400)
        x = figure_half(y)
        step = np.hypot(np.diff(x), np.diff(y))
        along = np.concatenate([[0.0], np.cumsum(step)])
        half = TOKENS["outline"]["dots"] // 2
        for side in (-1.0, 1.0):
            u = rng.uniform(0, along[-1], half)
            xs.append(side * np.interp(u, along, x) + rng.normal(0, 0.004, half))
            ys.append(np.interp(u, along, y) + rng.normal(0, 0.004, half))
            groups.append(np.zeros(half, np.int8))
            alphas.append(np.ones(half, np.float32))

        # Face lines: the desk face's contour lines, wider apart, bowed over the crown and under the chin.
        lines = []
        y0 = HEAD_TOP + 0.014
        while y0 < CHIN - 0.012:
            bend = 2.0 * (y0 / HEAD_TOP) ** 2 if y0 < 0 else -1.25 * (y0 / CHIN) ** 2
            hw = float(head_half(np.array(y0)))
            for _ in range(5):
                hw = max(0.0, float(head_half(np.array(y0 + bend * hw * hw))) - 0.013)
            if hw > 0.02:
                lines.append((y0, bend, hw))
            y0 += TOKENS["fill"]["gap"]
        total = sum(hw for _, _, hw in lines)
        for y0, bend, hw in lines:
            n = max(8, round(TOKENS["fill"]["dots"] * hw / total))
            lx = rng.uniform(-hw, hw, n)
            xs.append(lx)
            ys.append(y0 + bend * lx * lx + rng.normal(0, 0.002, n))
            groups.append(np.ones(n, np.int8))
            alphas.append((TOKENS["fill"]["alpha"] * _smooth(hw, hw * 0.75, np.abs(lx))).astype(np.float32))

        # Rings behind the head: only the parts outside the figure.
        rings = TOKENS["rings"]
        for k in range(rings["count"]):
            r = rings["first"] + k * rings["gap"]
            a = rng.uniform(0, 2 * math.pi, rings["dots"])
            rx, ry = r * np.cos(a), r * np.sin(a)
            outside = np.abs(rx) > figure_half(ry) + 0.02
            xs.append(rx[outside])
            ys.append(ry[outside])
            groups.append(np.full(int(outside.sum()), 2, np.int8))
            alphas.append(np.full(int(outside.sum()), rings["alpha"], np.float32))

        idx = self._to_pixels(np.concatenate(xs), np.concatenate(ys))
        keep = idx >= 0
        return idx[keep], np.concatenate(groups)[keep], np.concatenate(alphas)[keep]

    def _core_image(self) -> np.ndarray:
        """The orange core's glow at full strength, hot in the middle, cut to the box `_core_box` where it shows.
        Scaled by the breath each frame."""
        core = TOKENS["core"]
        sigma = core["radius"] * core["spread"]
        reach = 4 * sigma * self._s  # pixels: beyond this the glow is under one level
        cx, cy = self._cx, self._cy + core["y"] * self._s
        y0, y1 = max(0, int(cy - reach)), min(self.h, int(cy + reach) + 1)
        x0, x1 = max(0, int(cx - reach)), min(self.w, int(cx + reach) + 1)
        self._core_box = (y0, y1, x0, x1)
        ys, xs = np.mgrid[y0:y1, x0:x1].astype(np.float32)
        x, y = (xs - cx) / self._s, (ys - cy) / self._s
        g = np.exp(-(x * x + y * y) / (2 * sigma ** 2))[..., None]
        orange, hot = np.array(core["color"], np.float32), np.array(core["hot"], np.float32)
        return (core["peak"] * (orange * g + (hot - orange) * g ** 4)).astype(np.float32)

    # -- every frame

    def frame(self, t: float) -> np.ndarray:
        """The face at `t`. It moves slowly, so it is drawn 15 times a second and each drawing is sent twice."""
        step = math.floor(t * TOKENS["draws"])
        if step == self._last_step and self._last is not None:
            return self._last
        started = self.clock()
        self._last = self._draw(step / TOKENS["draws"])
        self._last_step = step
        self._watch_speed((self.clock() - started) * 1000)
        return self._last

    def _draw(self, t: float) -> np.ndarray:
        breath = 0.5 - 0.5 * math.cos(2 * math.pi * t / TOKENS["breath"])  # 0 at t=0: fades in from its low
        core = TOKENS["core"]
        core_gain = core["low"] + (core["high"] - core["low"]) * breath
        outline = TOKENS["outline"]["bright"] * (1 + TOKENS["outline_breath"] * (2 * breath - 1))
        gains = np.array([outline, 1.0, 1.0], np.float32)

        k = self.keep
        idx = self._dots[::k]
        weights = self._alpha[::k] * gains[self._group[::k]]

        plume = TOKENS["plume"]
        life = self._plume_life
        age = ((t / life + self._plume_phase) % 1.0) * life
        py = HEAD_TOP + 0.01 - plume["rise"] * age
        px = self._plume_x * (1 + 0.6 * age / life) + 0.01 * np.sin(2.1 * t + self._plume_phase * 6.28)
        pidx = self._to_pixels(px[::k], py[::k])
        palpha = plume["alpha"] * np.minimum(1.0, age / plume["fade"]) * (1 - age / life)
        live = pidx >= 0
        idx = np.concatenate([idx, pidx[live]])
        weights = np.concatenate([weights, palpha[::k][live].astype(np.float32)])

        intensity = np.bincount(idx, weights=weights, minlength=self.w * self.h).astype(np.float32)
        intensity = np.minimum(intensity.reshape(self.h, self.w), 1.5)
        intensity *= self._row_fade
        layer = intensity[..., None] * np.array(TOKENS["color"], np.float32)
        y0, y1, x0, x1 = self._core_box
        layer[y0:y1, x0:x1] += self._core * core_gain

        small = layer[0::2, 0::2] + layer[1::2, 0::2]
        small += layer[0::2, 1::2]
        small += layer[1::2, 1::2]
        glow = _box(_box(small, 3), 3)
        glow *= 0.25 * TOKENS["bloom"] * TOKENS["bloom_gain"]

        layer += self._background
        layer += np.repeat(np.repeat(glow, 2, axis=0), 2, axis=1)
        np.clip(layer, 0, TOKENS["cap"], out=layer)
        half = layer.astype(np.uint8)
        return np.repeat(np.repeat(half, 2, axis=0), 2, axis=1)

    def _watch_speed(self, ms: float) -> None:
        if self.keep > 1:
            return
        self._slow = self._slow + 1 if ms > TOKENS["slow_ms"] else 0
        if self._slow >= 30:
            self.keep = 2
            log.info("Meetingport: the face is slow on this PC (%.0f ms a frame), so it draws half the dots", ms)
