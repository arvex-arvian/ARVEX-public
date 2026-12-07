"""Pure gesture logic for the Air Control spike (#1207). No camera, no Windows calls, so it is easy to test.

Hand points come from MediaPipe's 21 hand landmarks, as (x, y) in 0..1 of the camera frame:
0 wrist, 4 thumb tip, 8 index tip, 9 middle-finger knuckle, 12 middle tip.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

WRIST, THUMB_TIP, INDEX_TIP, MIDDLE_KNUCKLE, MIDDLE_TIP = 0, 4, 8, 9, 12

PINCH_ON = 0.28  # thumb-to-finger gap, as a share of hand size, that counts as a pinch
PINCH_OFF = 0.42  # the gap must open past this before the pinch ends (stops flicker)
HOLD_SECONDS = 0.35  # a pinch held longer than this grabs the window instead of clicking
CLICK_MAX_MOVE = 0.03  # a click may drift this far (share of the screen) and still count
FLICK_SPEED = 2.2  # screen-widths per second at release that counts as a throw
ACTIVE_BOX = (0.15, 0.10, 0.85, 0.75)  # the part of the camera frame that maps to the whole desktop


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top

    @property
    def centre(self) -> tuple[float, float]:
        return (self.left + self.right) / 2, (self.top + self.bottom) / 2


def dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def hand_size(points: list[tuple[float, float]]) -> float:
    """Wrist to middle knuckle: shrinks as the hand moves away from the camera, so gaps are measured against it."""
    return max(dist(points[WRIST], points[MIDDLE_KNUCKLE]), 1e-6)


def gap(points: list[tuple[float, float]], tip: int) -> float:
    return dist(points[THUMB_TIP], points[tip]) / hand_size(points)


def to_screen(x: float, y: float, desktop: Rect, box: tuple[float, float, float, float] = ACTIVE_BOX,
              mirror: bool = True) -> tuple[float, float]:
    """Camera point to desktop pixels. The camera image is mirrored so moving your hand right moves the cursor right."""
    if mirror:
        x = 1.0 - x
    x0, y0, x1, y1 = box
    u = min(max((x - x0) / (x1 - x0), 0.0), 1.0)
    v = min(max((y - y0) / (y1 - y0), 0.0), 1.0)
    return desktop.left + u * (desktop.width - 1), desktop.top + v * (desktop.height - 1)


@dataclass
class Smoother:
    """One-euro style smoothing: steady when the hand is still, quick when it moves fast."""

    slow: float = 0.15  # weight of a new point when the hand barely moves
    fast: float = 0.7  # weight when it moves quickly
    speed_for_fast: float = 60.0  # pixels per frame that counts as quick
    last: tuple[float, float] | None = None

    def __call__(self, p: tuple[float, float]) -> tuple[float, float]:
        if self.last is None:
            self.last = p
            return p
        step = dist(p, self.last)
        a = self.slow + (self.fast - self.slow) * min(step / self.speed_for_fast, 1.0)
        self.last = (self.last[0] + a * (p[0] - self.last[0]), self.last[1] + a * (p[1] - self.last[1]))
        return self.last

    def reset(self) -> None:
        self.last = None


@dataclass
class Event:
    kind: str  # "click", "right_click", "grab", "drag", "drop", "throw"
    at: tuple[float, float]
    direction: tuple[float, float] = (0.0, 0.0)  # for "throw": unit vector of the flick


@dataclass
class Gestures:
    """Turns hand frames into events. Quick pinch = click, middle-finger pinch = right click,
    pinch and hold = grab the window, move while holding = drag, let go fast = throw it to the next screen."""

    screen_width: float
    pinched: bool = False
    right_pinched: bool = False
    grabbing: bool = False
    since: float = 0.0
    start: tuple[float, float] = (0.0, 0.0)
    trail: list[tuple[float, float, float]] = field(default_factory=list)  # (t, x, y) for the flick speed

    def update(self, points: list[tuple[float, float]] | None, cursor: tuple[float, float], now: float) -> list[Event]:
        events: list[Event] = []
        if points is None:  # hand lost: end any pinch quietly, never leave a window stuck in a grab
            if self.grabbing:
                events.append(Event("drop", cursor))
            self.pinched = self.right_pinched = self.grabbing = False
            self.trail.clear()
            return events

        self.trail.append((now, *cursor))
        self.trail = [p for p in self.trail if now - p[0] <= 0.15]

        g = gap(points, INDEX_TIP)
        if not self.pinched and g < PINCH_ON:
            self.pinched, self.since, self.start = True, now, cursor
        elif self.pinched and g > PINCH_OFF:
            events.extend(self._release(cursor, now))
            self.pinched = False
        elif self.pinched and not self.grabbing and now - self.since >= HOLD_SECONDS:
            self.grabbing = True
            events.append(Event("grab", self.start))
        elif self.grabbing:
            events.append(Event("drag", cursor))

        if not self.pinched:
            r = gap(points, MIDDLE_TIP)
            if not self.right_pinched and r < PINCH_ON:
                self.right_pinched = True
                events.append(Event("right_click", cursor))
            elif self.right_pinched and r > PINCH_OFF:
                self.right_pinched = False
        return events

    def _release(self, cursor: tuple[float, float], now: float) -> list[Event]:
        if self.grabbing:
            self.grabbing = False
            v = self.velocity()
            speed = math.hypot(*v) / self.screen_width
            if speed >= FLICK_SPEED:
                n = math.hypot(*v)
                return [Event("throw", cursor, (v[0] / n, v[1] / n))]
            return [Event("drop", cursor)]
        if dist(cursor, self.start) / self.screen_width <= CLICK_MAX_MOVE:
            return [Event("click", self.start)]
        return []

    def velocity(self) -> tuple[float, float]:
        """Pixels per second over the last ~0.15 s."""
        if len(self.trail) < 2:
            return 0.0, 0.0
        (t0, x0, y0), (t1, x1, y1) = self.trail[0], self.trail[-1]
        dt = max(t1 - t0, 1e-3)
        return (x1 - x0) / dt, (y1 - y0) / dt


def throw_target(monitors: list[Rect], here: Rect, direction: tuple[float, float]) -> Rect | None:
    """The screen a flick points at: the closest other screen whose centre lies within 60 degrees of the flick."""
    cx, cy = here.centre
    best, best_score = None, math.inf
    for m in monitors:
        if m == here:
            continue
        mx, my = m.centre
        dx, dy = mx - cx, my - cy
        d = math.hypot(dx, dy)
        if d == 0:
            continue
        cos = (dx * direction[0] + dy * direction[1]) / d
        if cos < 0.5:
            continue
        score = d / cos  # nearer and straighter wins
        if score < best_score:
            best, best_score = m, score
    return best


def place_on(window: Rect, source: Rect, target: Rect) -> Rect:
    """Same relative spot and size on the new screen, shrunk to fit if the new screen is smaller."""
    w = min(window.width, target.width)
    h = min(window.height, target.height)
    fx = (window.left - source.left) / max(source.width - window.width, 1)
    fy = (window.top - source.top) / max(source.height - window.height, 1)
    fx, fy = min(max(fx, 0.0), 1.0), min(max(fy, 0.0), 1.0)
    left = target.left + round(fx * (target.width - w))
    top = target.top + round(fy * (target.height - h))
    return Rect(left, top, left + w, top + h)


def monitor_at(monitors: list[Rect], x: float, y: float) -> Rect | None:
    for m in monitors:
        if m.left <= x < m.right and m.top <= y < m.bottom:
            return m
    return None


def desktop_of(monitors: list[Rect]) -> Rect:
    return Rect(min(m.left for m in monitors), min(m.top for m in monitors),
                max(m.right for m in monitors), max(m.bottom for m in monitors))
