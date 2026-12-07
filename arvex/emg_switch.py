"""Muscle-signal (EMG) and blink switch, the ARVEX side (#1933, research and prototype). No hardware is bought.

A BioAmp-style sensor on an ESP32 sends its signal's envelope (how strong the muscle is working, 0..1 after the
board's own filtering) to ARVEX on the home network. This module turns that stream into deliberate gestures, and
nothing else:

- `calibrate(rest, flex)`: per person, from a few seconds at rest and a few clenches, the "on" level sits between
  the two, with a separate lower "off" level so a held clench doesn't flicker.
- `Switch.update(level, now)`: a clench is a rise above "on" lasting at least `MIN_HOLD` (a twitch or one noisy
  sample is ignored), ended by staying under "off" for `RELEASE` (one dropped sample doesn't end it). A second
  clench starting within `DOUBLE_GAP` of the first one's end makes a double. Signals are ignored, and a waiting
  single is dropped, while ARVEX speaks (`muted`), for `REFRACTORY` after each gesture and after a gap in the
  stream (`LINK_GAP`). A clench only starts once the level has been under "off" again.

What a gesture does is the owner's choice later, with the same safety as the desk: a single clench may toggle the
lights or wake ARVEX; only a **double** clench may move the desk, and "stop" always works. Nothing leaves the PC.
"""

from __future__ import annotations

from dataclasses import dataclass

MIN_HOLD = 0.15  # seconds above "on" before it counts: shorter is a twitch or noise
MAX_HOLD = 2.0  # longer is not a clench gesture (a held jaw, chewing): ignored
DOUBLE_GAP = 0.6  # a second clench starting this soon after the first one ends makes a double
RELEASE = 0.08  # under "off" this long ends a clench, so one dropped sample or electrode flicker doesn't
LINK_GAP = 0.25  # no sample for this long means the link dropped: a half-seen gesture is forgotten
REFRACTORY = 0.8  # after a gesture, nothing for this long


class CalibrationError(ValueError):
    pass


@dataclass(frozen=True)
class Levels:
    on: float
    off: float


def calibrate(rest: list[float], flex: list[float]) -> Levels:
    """The on and off levels for one person, from samples at rest and while clenching."""
    if len(rest) < 10 or len(flex) < 10:
        raise CalibrationError("need a few seconds of rest and a few clenches")
    rest_top = sorted(rest)[int(len(rest) * 0.95)]  # ignore the odd spike at rest
    flex_mid = sorted(flex)[len(flex) // 2]
    if flex_mid < rest_top * 1.5 or flex_mid - rest_top < 0.05:
        raise CalibrationError("the clench isn't clearly stronger than rest: move the electrodes and try again")
    return Levels(on=rest_top + 0.6 * (flex_mid - rest_top), off=rest_top + 0.3 * (flex_mid - rest_top))


class Switch:
    def __init__(self, levels: Levels) -> None:
        self.levels = levels
        self.muted = False  # set while ARVEX speaks
        self._armed = False  # the level has been under "off" since the switch last started listening
        self._rise: float | None = None  # when the current clench went above "on"
        self._fall: float | None = None  # when it went under "off", if it hasn't come back up
        self._pending: float | None = None  # end of a single clench waiting to see if a second one follows
        self._last_sample: float | None = None
        self._quiet_until = 0.0

    def _forget(self) -> None:
        self._armed = False
        self._rise = self._fall = self._pending = None

    def update(self, level: float, now: float) -> list[str]:
        """Events for one sample: "single" or "double" when a gesture is complete, else []."""
        if self._last_sample is not None and now - self._last_sample > LINK_GAP:
            self._forget()  # the link dropped: a late sample must not complete an old gesture
        self._last_sample = now
        if self.muted or now < self._quiet_until:
            self._forget()
            return []
        if self._pending is not None and self._rise is None and now - self._pending > DOUBLE_GAP:
            self._pending, self._quiet_until = None, now + REFRACTORY
            return ["single"]
        if self._rise is None:
            if level <= self.levels.off:
                self._armed = True
            elif level >= self.levels.on and self._armed:
                self._rise = now
            return []
        if level > self.levels.off:
            self._fall = None  # back up: a dropout, not a release
            if self._pending is not None and now - self._rise > MAX_HOLD:
                self._pending = None  # a held jaw right after a clench is unclear, so nothing happens
            return []
        if self._fall is None:
            self._fall = now
        if now - self._fall < RELEASE:
            return []
        end, held = self._fall, self._fall - self._rise  # the clench ended when it first fell under "off"
        self._rise = self._fall = None
        if not MIN_HOLD <= held <= MAX_HOLD:
            return []
        if self._pending is not None:
            self._pending, self._quiet_until = None, now + REFRACTORY
            return ["double"]
        self._pending = end
        return []
