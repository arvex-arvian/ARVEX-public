"""Air Control's frame loop (#1209): one webcam frame at a time, to the mouse and the glowing cursor (#1211).

A mixin for `AirControl` (arvex/aircontrol.py), which owns the state it reads. Only `_step` reaches the mouse,
and only once armed and not paused. Cursor positions and frames are never logged.
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

from .aircursor import AirState
from .airgestures import INDEX_TIP, NO_HAND_SECONDS, FistHold, Point, is_fist, to_screen

if TYPE_CHECKING:
    from .aircontrol import AirControl

log = logging.getLogger(__name__)

LOCK_CHECK_SECONDS = 0.25  # how often the lock screen is looked for
CAMERA_LOST_SECONDS = 2.0  # the camera giving no frames for this long ends the session
DIM = AirState("paused")  # the glowing cursor's look while paused or with no hand in view


class AirLoop:
    """The worker thread's side of `AirControl`."""

    def _run(self: AirControl) -> None:
        camera, hands = self._camera, self._hands
        assert camera is not None and hands is not None
        started = last_frame = self._clock()
        try:
            self._start_cursor()
            while not self._stop.is_set():
                reason = self._check()
                if reason:
                    self.stop(reason)
                    break
                ok, frame = camera.read()
                now = self._clock()
                if not ok or frame is None:
                    if now - last_frame > CAMERA_LOST_SECONDS:
                        self.stop("camera lost")
                        break
                    time.sleep(0.01)
                    continue
                last_frame = now
                self._step(hands.detect(frame, int((now - started) * 1000)), now)
        except Exception as exc:  # the library or the camera raising must end the session, not the thread silently
            log.warning("Air Control stopped after an error (%s)", type(exc).__name__)
            self.stop("error")
        finally:
            self._finish(camera, hands)

    def _check(self: AirControl) -> str | None:
        try:
            reason = self.should_run()
            now = self._clock()
            if not reason and now - self._last_lock_check >= LOCK_CHECK_SECONDS:
                self._last_lock_check = now
                reason = "locked" if self._locked() else None
            return reason
        except Exception as exc:
            log.warning("Air Control's stop check failed (%s)", type(exc).__name__)
            return "error"

    def _step(self: AirControl, points: list[Point] | None, now: float) -> None:
        """One frame. Only here does anything reach the mouse, and only while armed and not paused."""
        if not self._armed.is_set():
            return
        if self._paused:
            if self._mode != "paused":  # dim once on entering the pause, not on every frame
                self._hold_still()
                self._set_mode("paused")
            return
        if self._mode == "paused":  # resumed by voice
            self._set_mode("active")
        wall = self.wall  # the wall touchscreen (#2166) takes the frame instead of the air mouse; a fist still pauses
        if wall is not None:
            if points is not None:
                self._last_hand = now
                fist = is_fist(points)
                if self._fist.update(fist, now):
                    self._fist_pause()
                if fist:  # never the air mouse's cursor or clicks while the wall is on, even before the pause
                    return
            if not wall.step(points, now, self._mouse):
                self.stop("blocked")
            return
        if points is None:
            if now - self._last_hand > NO_HAND_SECONDS and self._mode != "nohand":
                self._hold_still()
                self._set_mode("nohand")
            return
        self._last_hand = now
        if self._fist.update(is_fist(points), now):
            self._fist_pause()
            return
        self._set_mode("active")
        cursor = self._smoother(to_screen(*points[INDEX_TIP], self.desktop))
        if not self._mouse.move_mouse(*cursor):
            self.stop("blocked")
            return
        events = self._gestures.update(points, cursor, now)
        self._show_cursor(AirState("active", self._pinch() or ("left" if events else None)))
        for event in events:
            if not self._mouse.click(right=event.kind == "right_click"):
                self.stop("blocked")
                return

    def _pinch(self: AirControl) -> str | None:
        """Which pinch is closed right now, for the ring on the glowing cursor."""
        if self._gestures.pinched:
            return "left"
        return "right" if self._gestures.right_pinched else None

    def _fist_pause(self: AirControl) -> None:
        with self._lock:
            self._paused = True  # a fist pauses; only the voice resumes, so a stray hand shape can't
        self._hold_still()
        self._set_mode("paused", "fist")

    def _hold_still(self: AirControl) -> None:
        self._smoother.reset()
        self._gestures.reset()
        self._fist = FistHold()
        self._show_cursor(DIM)

    def _start_cursor(self: AirControl) -> None:
        """The glowing cursor opens hidden; it shows once armed. Off (one log line) where it can't be drawn."""
        try:
            self._cursor.update(None)
            self._cursor.start()
        except Exception as exc:  # an optional overlay never stops Air Control
            log.warning("Air cursor didn't start (%s)", type(exc).__name__)

    def _show_cursor(self: AirControl, state: AirState | None) -> None:
        try:
            self._cursor.update(state)
        except Exception as exc:
            log.debug("Air cursor update failed (%s)", type(exc).__name__)

    def _stop_cursor(self: AirControl) -> None:
        self._show_cursor(None)
        try:
            self._cursor.stop()
        except Exception as exc:
            log.warning("Air cursor didn't stop (%s)", type(exc).__name__)
