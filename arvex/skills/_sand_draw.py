"""Drawing the sand show (#1719 part C1), ported from the prototype's `SandStage`: a gold stream with its grains,
then the ARVEX face forming out of it on the face screen. Only canvas calls (`delete`, `create_oval`,
`create_text`), so tests draw on a fake canvas. Used by the overlay child only.
"""

from __future__ import annotations

import math
import random
from collections import deque
from typing import Any, Protocol

from ._sand_model import SandModel, clamp

MAX_GRAINS = 900
GRAIN_COLOURS = ("#ffd27a", "#ffb938", "#ffe9b0", "#fff4c9")


class Canvas(Protocol):
    def delete(self, *tags: str) -> Any: ...
    def create_oval(self, *xy: float, **kw: Any) -> Any: ...
    def create_text(self, *xy: float, **kw: Any) -> Any: ...


def mix(c1: str, c2: str, k: float) -> str:
    k = clamp(k)
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#{:02x}{:02x}{:02x}".format(*(int(x + (y - x) * k) for x, y in zip(a, b, strict=True)))


class Grain:
    __slots__ = ("screen", "x", "y", "vx", "vy", "life", "age", "r", "col")

    def __init__(self, screen: str, x: float, y: float, vx: float, vy: float, life: float, r: float, col: str):
        self.screen, self.x, self.y, self.vx, self.vy = screen, x, y, vx, vy
        self.life, self.age, self.r, self.col = life, 0.0, r, col


class SandArt:
    """One show's drawing state. `sizes` maps each of this PC's route screens to its (width, height)."""

    def __init__(self, model: SandModel, sizes: dict[str, tuple[int, int]], seed: int = 5) -> None:
        self.model, self.sizes = model, sizes
        self.rng = random.Random(seed)
        self.grains: list[Grain] = []
        self.hist: deque[tuple[str, float, float]] = deque(maxlen=10)
        self.last_t = 0.0
        self.face_pts = _face_points(sizes[model.face]) if model.face in sizes else []

    def frame(self, t: float, canvases: dict[str, Canvas]) -> None:
        dt = clamp(t - self.last_t, 1e-3, 0.1)
        self.last_t = t
        hd = self.model.head(t)
        head: tuple[str, float, float] | None = None
        if hd is not None and hd[0] in self.sizes:
            sid, fx, fy = hd
            w, h = self.sizes[sid]
            head = (sid, fx * w, fy * h)
            self._spawn(*head, s=min(w, h) / 1080)
            self.hist.append(head)
        elif hd is None:
            self.hist.clear()
        self._step(dt)
        k = self.model.k(t)
        for sid, cv in canvases.items():
            self._window(sid, cv, head, t, k)

    def _spawn(self, sid: str, hx: float, hy: float, s: float) -> None:
        rng = self.rng
        for _ in range(4):
            self.grains.append(Grain(sid, hx + rng.uniform(-6, 6), hy + rng.uniform(-6, 6), rng.uniform(-70, 70),
                                     rng.uniform(-60, 70), rng.uniform(0.4, 0.9),
                                     rng.uniform(2.2, 4.6) * max(s, 0.8), rng.choice(GRAIN_COLOURS)))

    def _step(self, dt: float) -> None:
        for g in self.grains:
            g.age += dt
            g.x += g.vx * dt
            g.y += g.vy * dt
            g.vy += 520.0 * dt
            g.vx *= 0.985
        self.grains = [g for g in self.grains if g.age < g.life][-MAX_GRAINS:]

    def _window(self, sid: str, cv: Canvas, head: tuple[str, float, float] | None, t: float, k: float) -> None:
        cv.delete("all")
        w, h = self.sizes[sid]
        s = max(min(w, h) / 1080, 0.8)
        for g in self.grains:
            if g.screen == sid:
                kk = g.age / g.life
                r = g.r * (1 - 0.5 * kk)
                cv.create_oval(g.x - r, g.y - r, g.x + r, g.y + r, fill=mix(g.col, "#000000", kk * 0.9), outline="")
        n = len(self.hist)
        for i, (s2, x, y) in enumerate(self.hist):
            if s2 == sid and n > 2:
                rr = (3 + 8 * i / n) * s
                cv.create_oval(x - rr, y - rr, x + rr, y + rr, fill=mix("#000000", "#7a5a10", i / n), outline="")
        if head is not None and head[0] == sid:
            _, x, y = head
            for rr, col in ((24 * s, "#4a3300"), (14 * s, "#ffb938"), (7 * s, "#fff4c9")):
                cv.create_oval(x - rr, y - rr, x + rr, y + rr, fill=col, outline="")
        m = self.model
        if sid == m.face and self.face_pts and (k > 0.001 or (m.kind == "wake" and t >= m.t_travel1)):
            self._face(cv, w, h, s, t, k)

    def _face(self, cv: Canvas, w: int, h: int, s: float, t: float, k: float) -> None:
        col = mix("#ffd27a", "#5ee7ff", k)
        r = (2.6 + (0.6 * math.sin(t * 7) if k > 0.98 else 0.0)) * s
        d = 1 - k
        for tx, ty, sx, sy, sw in self.face_pts:
            dx, dy = (sx - tx) * d, (sy - ty) * d
            c, sn = math.cos(d * sw), math.sin(d * sw)
            x, y = tx + dx * c - dy * sn, ty + dx * sn + dy * c
            cv.create_oval(x - r, y - r, x + r, y + r, fill=col, outline="")
        if k > 0.9:
            cv.create_text(w / 2, h * 0.46 + 0.26 * min(w, h) + 70 * s, text="ARVEX",
                           fill=mix("#000000", "#5ee7ff", clamp((k - 0.9) * 10)),
                           font=("Segoe UI Black", int(46 * s), "bold"))
        fl = self.model.flash(t)
        if fl > 0:
            rr = (0.3 + (1 - fl) * 1.6) * min(w, h) * 0.5
            cx, cy = w / 2, h * 0.46
            cv.create_oval(cx - rr, cy - rr, cx + rr, cy + rr, outline=mix("#000000", "#aaffff", fl),
                           width=int(10 * s) + 2)


def _face_points(size: tuple[int, int]) -> list[tuple[float, float, float, float, float]]:
    """The face's dots (target x, y, start x, y, swirl): a ring, two eyes and a smile, as in the prototype."""
    w, h = size
    r = random.Random(77)
    cx, cy, big = w / 2, h * 0.46, 0.26 * min(w, h)
    targets = [(cx + big * math.cos(2 * math.pi * i / 170), cy + big * math.sin(2 * math.pi * i / 170))
               for i in range(170)]
    for sg in (-1, 1):
        targets += [(cx + sg * 0.42 * big + 0.12 * big * math.cos(2 * math.pi * i / 20),
                     cy - 0.22 * big + 0.12 * big * math.sin(2 * math.pi * i / 20)) for i in range(20)]
    for i in range(50):
        a = math.radians(25 + 130 * i / 49)  # below the eyes, curving down: a smile
        targets.append((cx + 0.55 * big * math.cos(a), cy + 0.12 * big + 0.55 * big * math.sin(a)))
    out = []
    for tx, ty in targets:
        a = r.uniform(0, 2 * math.pi)
        d = r.uniform(0.3, 0.75) * max(w, h) * 0.5
        out.append((tx, ty, cx + d * math.cos(a), cy + d * math.sin(a), r.uniform(-1.6, 1.6)))
    return out
