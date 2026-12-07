"""Wall touchscreen, the pure part (#1946): a camera watches a wall, a projected picture or a spare screen, and a
fingertip on it works like a finger on a touchscreen.

- `Calibration`: Dilshan touches the four corners of the surface once (top-left, top-right, bottom-right,
  bottom-left); a perspective transform (a homography, solved from those four points) then maps any camera point on
  the surface to a screen pixel, whatever angle the camera sees it from.
- `WallTouch`: a pinch (Air Control's thumb-index rule, so the same hand tracking and thresholds) is the finger down;
  a quick pinch that stays put is a tap (click), a pinch that moves is a drag, and opening it lifts the finger.

No camera, model or mouse here: the hand points come in, screen points and events go out, so it runs and is tested
anywhere. Like Air Control it will be off unless asked, on Dilshan's voice, with frames kept on the PC.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

import numpy as np

from .airgestures import CLICK_MAX_MOVE, HOLD_SECONDS, INDEX_TIP, PINCH_OFF, PINCH_ON, Point, dist, gap

CORNERS = ("top-left", "top-right", "bottom-right", "bottom-left")
MIN_CORNER_SIN = 0.2  # each corner must turn at least ~12 degrees: flatter means three corners nearly in a line
LIFT_GRACE_SECONDS = 0.25  # the hand or fingertip may vanish this long (a dropped frame) before the finger lifts


class CalibrationError(ValueError):
    pass


def check_corners(points: list[Point]) -> None:
    """Raise unless the four camera points, in CORNERS order, make a convex quad going clockwise on the picture
    (y grows downward), with no corner nearly flat: a crossed quad means they were touched out of order."""
    for i in range(4):
        (ax, ay), (bx, by), (cx, cy) = points[i - 1], points[i], points[(i + 1) % 4]
        e1, e2 = (bx - ax, by - ay), (cx - bx, cy - by)
        size = dist((0, 0), e1) * dist((0, 0), e2)
        if size < 1e-12 or (e1[0] * e2[1] - e1[1] * e2[0]) / size < MIN_CORNER_SIN:
            raise CalibrationError(
                "the corners don't make a proper four-sided shape: touch the four corners again, top-left first"
            )


def homography(src: list[Point], dst: list[Point]) -> np.ndarray:
    """The 3x3 perspective transform taking the four `src` points to the four `dst` points."""
    rows, rhs = [], []
    for (x, y), (u, v) in zip(src, dst, strict=True):
        rows += [[x, y, 1, 0, 0, 0, -u * x, -u * y], [0, 0, 0, x, y, 1, -v * x, -v * y]]
        rhs += [u, v]
    try:
        h = np.linalg.solve(np.array(rows, float), np.array(rhs, float))
    except np.linalg.LinAlgError as exc:
        raise CalibrationError("three of the corners are in a line: touch the four corners again") from exc
    return np.append(h, 1.0).reshape(3, 3)


@dataclass
class Calibration:
    width: int
    height: int
    points: list[Point] = field(default_factory=list)
    _h: np.ndarray | None = field(default=None, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        points, self.points = list(self.points), []
        if len(points) > 4:
            raise CalibrationError("a surface has four corners")
        for p in points:
            self.add(p)

    @property
    def next_corner(self) -> str | None:
        return CORNERS[len(self.points)] if len(self.points) < 4 else None

    def add(self, camera_point: Point) -> str | None:
        """Record the corner just touched; returns the next corner to touch, or None when calibrated.
        A bad fourth corner raises CalibrationError and starts over from the top-left corner."""
        if self.next_corner is None:
            raise CalibrationError("already calibrated")
        points = [*self.points, camera_point]
        if len(points) == 4:
            screen = [(0, 0), (self.width - 1, 0), (self.width - 1, self.height - 1), (0, self.height - 1)]
            try:
                check_corners(points)
                self._h = homography(points, screen)
            except CalibrationError:
                self.points = []
                raise
        self.points = points
        return self.next_corner

    def to_screen(self, camera_point: Point) -> Point | None:
        """The screen pixel for a camera point on the surface, or None when it falls off the surface."""
        if self._h is None:
            raise CalibrationError("not calibrated yet")
        u, v, w = self._h @ np.array([camera_point[0], camera_point[1], 1.0])
        if abs(w) < 1e-9:
            return None
        x, y = u / w, v / w
        if not (-0.5 <= x <= self.width - 0.5 and -0.5 <= y <= self.height - 0.5):
            return None
        return round(x, 1), round(y, 1)


@dataclass(frozen=True)
class Touch:
    """One touch event. "down", "move" and "up" are the finger itself, as a touchscreen reports it: a consumer that
    drives a mouse presses on down, moves on move and releases on up (a down and up in place is already a click).
    "tap" comes after the "up" of a quick touch that stayed put, for consumers that only want clicks. Act on one
    or the other, never both, or every tap clicks twice."""

    kind: Literal["down", "move", "up", "tap"]
    at: Point


class WallTouch:
    """Hand points per frame in, touch events out. The fingertip is the index tip; the pinch is the finger down."""

    def __init__(self, calibration: Calibration) -> None:
        self.cal = calibration
        self.down_at: Point | None = None
        self.down_t = 0.0
        self.moved = False
        self.last: Point | None = None
        self.lost_since: float | None = None

    def update(self, points: list[Point] | None, now: float) -> list[Touch]:
        at = self.cal.to_screen(points[INDEX_TIP]) if points else None
        if at is None:  # the hand left the camera's view, or the finger left the surface
            if self.lost_since is None:
                self.lost_since = now
            return self._lift(now, tap=False) if now - self.lost_since > LIFT_GRACE_SECONDS else []
        self.lost_since = None
        pinch = gap(points, INDEX_TIP)
        if self.down_at is None:
            if pinch < PINCH_ON:
                self.down_at, self.down_t, self.moved, self.last = at, now, False, at
                return [Touch("down", at)]
            return []
        if pinch > PINCH_OFF:
            return self._lift(now)
        if dist(at, self.down_at) / self.cal.width > CLICK_MAX_MOVE:
            self.moved = True
        self.last = at
        return [Touch("move", at)] if self.moved else []

    def _lift(self, now: float, tap: bool = True) -> list[Touch]:
        if self.down_at is None:
            return []
        at, start, quick = self.last or self.down_at, self.down_at, now - self.down_t <= HOLD_SECONDS
        tapped = tap and not self.moved and quick
        self.down_at = self.last = None
        return [Touch("up", at)] + ([Touch("tap", start)] if tapped else [])
