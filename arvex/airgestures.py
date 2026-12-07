"""Pure gesture logic for Air Control (#1209), ported from the Air Control spike (#1207).

No camera, no mediapipe, no Windows calls, so it runs and is tested anywhere. Hand points are MediaPipe's 21
landmarks as (x, y) in 0..1 of the camera frame: 0 wrist, 4 thumb tip, 6/10/14/18 finger middle joints,
8/12/16/20 finger tips, 9 middle-finger knuckle.

This file only makes clicks. A pinch held longer than HOLD_SECONDS ends with no click at all, so grab and
drag (#1210) can use it later without a held pinch ever clicking by accident.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

WRIST, THUMB_TIP, INDEX_TIP, MIDDLE_KNUCKLE, MIDDLE_TIP = 0, 4, 8, 9, 12
FINGER_JOINTS = ((6, 8), (10, 12), (14, 16), (18, 20))  # (middle joint, tip) of index, middle, ring, little

PINCH_ON = 0.28  # thumb-to-finger gap, as a share of hand size, that counts as a pinch
PINCH_OFF = 0.42  # the gap must open past this before the pinch ends (stops flicker)
HOLD_SECONDS = 0.35  # a pinch held longer than this is not a click
CLICK_MAX_MOVE = 0.03  # a click may drift this far (share of the screen width) and still count
FIST_SECONDS = 0.5  # a closed fist held this long pauses control
NO_HAND_SECONDS = 1.0  # no hand in view for longer than this stops the cursor
ACTIVE_BOX = (0.15, 0.10, 0.85, 0.75)  # the part of the camera frame that maps to the whole desktop

Point = tuple[float, float]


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


def dist(a: Point, b: Point) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def hand_size(points: list[Point]) -> float:
    """Wrist to middle knuckle: shrinks as the hand moves away from the camera, so gaps are measured against it."""
    return max(dist(points[WRIST], points[MIDDLE_KNUCKLE]), 1e-6)


def gap(points: list[Point], tip: int) -> float:
    return dist(points[THUMB_TIP], points[tip]) / hand_size(points)


def is_fist(points: list[Point]) -> bool:
    """All four fingers curled: each tip is nearer the wrist than its middle joint."""
    return all(dist(points[tip], points[WRIST]) < dist(points[joint], points[WRIST]) for joint, tip in FINGER_JOINTS)


def to_screen(x: float, y: float, desktop: Rect, box: tuple[float, float, float, float] = ACTIVE_BOX,
              mirror: bool = True) -> Point:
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
    last: Point | None = None

    def __call__(self, p: Point) -> Point:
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
    kind: str  # "click" or "right_click"
    at: Point


@dataclass
class Gestures:
    """Turns hand frames into click events. A quick thumb+index pinch clicks when it opens again; a thumb+middle
    pinch right-clicks once when it closes. Holding either never repeats, and a fist never clicks."""

    screen_width: float
    pinched: bool = False
    right_pinched: bool = False
    since: float = 0.0
    start: Point = (0.0, 0.0)

    def reset(self) -> None:
        """Forget any pinch in progress (hand lost, paused): nothing fires when it comes back."""
        self.pinched = self.right_pinched = False

    def update(self, points: list[Point] | None, cursor: Point, now: float) -> list[Event]:
        if points is None or is_fist(points):
            self.reset()
            return []
        events: list[Event] = []
        g = gap(points, INDEX_TIP)
        if not self.pinched and g < PINCH_ON:
            self.pinched, self.since, self.start = True, now, cursor
        elif self.pinched and g > PINCH_OFF:
            self.pinched = False
            quick = now - self.since <= HOLD_SECONDS
            if quick and dist(cursor, self.start) / self.screen_width <= CLICK_MAX_MOVE:
                events.append(Event("click", self.start))
        if not self.pinched:
            r = gap(points, MIDDLE_TIP)
            if not self.right_pinched and r < PINCH_ON:
                self.right_pinched = True
                events.append(Event("right_click", cursor))
            elif self.right_pinched and r > PINCH_OFF:
                self.right_pinched = False
        return events


@dataclass
class FistHold:
    """True once a fist has been held for FIST_SECONDS without a break."""

    since: float | None = None

    def update(self, fist: bool, now: float) -> bool:
        if not fist:
            self.since = None
            return False
        if self.since is None:
            self.since = now
        return now - self.since >= FIST_SECONDS
