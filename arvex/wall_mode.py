"""Wall touchscreen inside Air Control (#1946 step 2, #2166): calibrate the four corners, then touch to click.

Air Control already runs the camera and the hand model; with wall touch on, each frame's hand points go here instead
of the normal air mouse (`AirControl._step`). Off by default: `ARVEX_WALL_TOUCH=true` allows it, and only "calibrate
the wall" starts it, while Air Control is on. Nothing here opens a camera or a model. The wall maps to one screen,
`desktop` (the one the face is on), never the box around every monitor.

- **Calibrating**: the face shows the calibration screen (web/wall-card.js): a target in one corner and "Pinch on the
  top-left corner". Each pinch (Air Control's thumb-index rule) records where the index tip was; the pinch must open
  again before the next corner counts, so one long pinch is one corner. After the fourth, touch is on.
- **Touching**: `WallTouch` turns the pinch into a finger: the cursor follows the fingertip on the surface while it is
  down, a quick pinch that stays put is a click. A drag moves the cursor only: Air Control's mouse sends whole clicks,
  never a held button, so no button can stay down.

Every face message is `{"type": "wall", "state": ...}`: "corner" (with `corner` and `n`, plus `message`
saying why when a bad calibration starts again), "ready" or "off". Nothing is sent after "off".

Given the `corners` saved last time (arvex/wall_store.py) it starts straight in touch, with no corner card;
`calibrated` is called with the four corners when a calibration succeeds, so the caller can save them.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .airgestures import INDEX_TIP, PINCH_OFF, PINCH_ON, Point, gap
from .wall_touch import CORNERS, Calibration, CalibrationError, WallTouch

Send = Callable[[dict], None]
Calibrated = Callable[[list[Point]], None]


class WallMode:
    def __init__(self, desktop: Any, send: Send, corners: list[Point] | None = None,
                 calibrated: Calibrated | None = None) -> None:
        self.desktop, self._send, self._calibrated = desktop, send, calibrated
        size = max(int(desktop.width), 1), max(int(desktop.height), 1)
        self.cal = Calibration(*size, list(corners or ()))  # a bad saved set raises CalibrationError here
        self.touch: WallTouch | None = None
        self._pinched = False
        self._closed = False
        if self.cal.next_corner is None:
            self.touch = WallTouch(self.cal)
            self._say({"type": "wall", "state": "ready"})
        else:
            self._ask()

    @property
    def state(self) -> str:
        return "touch" if self.touch is not None else "calibrating"

    def step(self, points: list[Point] | None, now: float, mouse: Any) -> bool:
        """One frame. True when the frame was used here (Air Control's own pointer then does nothing with it);
        False only when the mouse refused, so Air Control stops as it does for its own moves."""
        if self.touch is None:
            self._calibrate(points)
            return True
        for event in self.touch.update(points, now):
            x, y = self.desktop.left + event.at[0], self.desktop.top + event.at[1]
            if event.kind in ("down", "move") and not mouse.move_mouse(x, y):
                return False
            if event.kind == "tap" and not (mouse.move_mouse(x, y) and mouse.click()):
                return False
        return True

    def close(self) -> None:
        self._say({"type": "wall", "state": "off"})
        self._closed = True  # a frame still being stepped on the worker thread can't bring the card back

    def _calibrate(self, points: list[Point] | None) -> None:
        if not points:
            self._pinched = False
            return
        pinch = gap(points, INDEX_TIP)
        if self._pinched:
            self._pinched = pinch < PINCH_OFF  # held: the same corner until it opens again
            return
        if pinch >= PINCH_ON:
            return
        self._pinched = True
        try:
            nxt = self.cal.add(points[INDEX_TIP])
        except CalibrationError as exc:
            self.cal = Calibration(self.cal.width, self.cal.height)  # start again from the first corner
            self._ask(str(exc))  # the reason stays on screen with the first corner's target
            return
        if nxt is None:
            self.touch = WallTouch(self.cal)
            self._say({"type": "wall", "state": "ready"})
            if self._calibrated is not None and not self._closed:  # turned off part way: the old file stays
                self._calibrated(list(self.cal.points))
        else:
            self._ask()

    def _ask(self, why: str = "") -> None:
        corner = self.cal.next_corner
        message: dict = {"type": "wall", "state": "corner", "corner": corner, "n": CORNERS.index(corner) + 1}
        if why:
            message["message"] = why
        self._say(message)

    def _say(self, message: dict) -> None:
        if not self._closed:
            self._send(message)
