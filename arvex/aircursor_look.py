# Air cursor look: the design values, the looks, and the pure tracker that turns a state into a frame.
# Part of arvex/aircursor.py (#1728).

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType
from typing import Literal

# Look and feel, in pixels at 100% scale (multiplied by the monitor scale when drawn). From the ui-designer.
AIR_CURSOR = MappingProxyType({
    "sprite_px": 96, "holo": "#43e0ff", "hot": "#e6fbff", "paused": "#7f9dab",
    "outline_rgba": (3, 7, 11, 0.6), "outline_px": 1,
    "core_r": 6, "core_r_pinch": 4, "hot_r": 2,
    "glow_r": 22, "glow_sigma": 7, "glow_alpha": 0.55,
    "ring_r": 14, "ring_pulse_px": 2, "ring_w": 2, "ring_alpha": 0.9,
    "ring_right_dash_deg": (60, 30),
    "grab_ring_r": 16, "grab_ring_w": 2.5, "grab_fill_alpha": 0.12,
    "paused_alpha": 0.6, "paused_stroke": 1.5,
    "pulse_frames": 8, "fps": 30,
    "release_fade_ms": 150, "release_ring_r_end": 18, "grab_ease_ms": 100, "pause_fade_ms": 200,
})

SCALES = (1.0, 1.25, 1.5, 2.0)  # sprites are drawn once per look and per monitor scale
TICK_MS = 16  # the position timer: the cursor is read this often
DEFAULT_SCALE = 1.0


class Look(Enum):
    HIDDEN = "hidden"
    ACTIVE = "active"
    PINCH = "pinch"
    GRAB = "grab"
    PAUSED = "paused"


# TODO(#1209): stand-in with the architect's shape; import the real AirState once on_state lands.
@dataclass(frozen=True)
class AirState:
    """What Air Control's loop (#1209) publishes. Off is `None`: there is no state at all."""

    mode: Literal["active", "paused"]
    pinch: Literal["left", "right"] | None = None
    grabbing: bool = False  # #1210 hold-to-grab


def look_for(state: AirState | None) -> Look:
    """The look for a state. Paused never shows a ring; grabbing wins over a plain pinch."""
    if state is None:
        return Look.HIDDEN
    if state.mode == "paused":
        return Look.PAUSED
    if state.grabbing:
        return Look.GRAB
    if state.pinch is not None:
        return Look.PINCH
    return Look.ACTIVE


def _steps(ms_key: str) -> int:
    return max(1, round(AIR_CURSOR[ms_key] / 1000 * AIR_CURSOR["fps"]))


FADE_STEPS = _steps("release_fade_ms")  # 5 frames
EASE_STEPS = _steps("grab_ease_ms")  # 3 frames
MIX_STEPS = _steps("pause_fade_ms")  # 6 frames


@dataclass(frozen=True)
class Frame:
    """One drawable picture (without the monitor scale). Equal frames need no redraw."""

    look: Look
    right: bool = False  # right-click pinch: the ring is dashed
    pulse: int = 0  # ring breathing frame, 0..pulse_frames-1
    fade: int = 0  # 1..FADE_STEPS while the ring fades after a release, else 0
    ease: int = 0  # GRAB: ring easing out to its steady size, 0..EASE_STEPS
    from_look: Look | None = None  # ACTIVE <-> PAUSED cross-fade: the look being left
    mix: int = 0  # cross-fade step, 1..MIX_STEPS


class LookTracker:
    """Turns the latest `AirState` and the clock into a `Frame`. Pure, so the timings are unit tested."""

    def __init__(self) -> None:
        self._look = Look.HIDDEN
        self._since = 0.0  # when `_look` began
        self._prev: Look | None = None  # the look before `_look`, for the cross-fade and the release fade
        self._right = False  # side of the last pinch, kept for the release fade

    def frame(self, state: AirState | None, now: float, reduced_motion: bool = False) -> Frame:
        look = look_for(state)
        if look is not self._look:
            self._prev, self._look, self._since = self._look, look, now
        if state is not None and state.pinch is not None:
            self._right = state.pinch == "right"
        if look is Look.HIDDEN:
            return Frame(Look.HIDDEN)
        elapsed = now - self._since
        fps = AIR_CURSOR["fps"]
        if look is Look.PINCH:
            pulse = 0 if reduced_motion else int(now * fps) % AIR_CURSOR["pulse_frames"]
            return Frame(look, right=self._right, pulse=pulse)
        if look is Look.GRAB:
            ease = EASE_STEPS
            if not reduced_motion and self._prev is Look.PINCH:
                ease = min(EASE_STEPS, int(elapsed * 1000 / AIR_CURSOR["grab_ease_ms"] * EASE_STEPS))
            return Frame(look, right=self._right, ease=ease)
        if look is Look.ACTIVE and self._prev in (Look.PINCH, Look.GRAB) and not reduced_motion:
            fade = int(elapsed * 1000 / AIR_CURSOR["release_fade_ms"] * FADE_STEPS) + 1
            if fade <= FADE_STEPS:
                return Frame(look, right=self._right, fade=fade)
        if self._prev in (Look.ACTIVE, Look.PAUSED) and look in (Look.ACTIVE, Look.PAUSED) and not reduced_motion:
            mix = int(elapsed * 1000 / AIR_CURSOR["pause_fade_ms"] * MIX_STEPS) + 1
            if mix <= MIX_STEPS:
                return Frame(look, from_look=self._prev, mix=mix)
        return Frame(look)
