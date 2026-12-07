"""Air Control (#1209): move the mouse with a hand in front of the webcam. The worker behind the skill.

One daemon thread per session owns the webcam, the hand model and the glowing cursor (#1211). It never touches
the mouse until `arm()` (ARVEX announces first, owner rule), and a `finally` always releases the camera, closes
the model, hides the cursor and reports "off", whatever stopped it. Clicks are one atomic down+up
(`winput.click`), so no button is ever left held. The devices live in `aircontrol_devices.py`, the frame loop
in `aircontrol_loop.py`.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import winput
from .aircontrol_devices import (  # noqa: F401 - re-exported: the skill and tests import them from here
    AirSetupError,
    Camera,
    HandModel,
    Opener,
    open_real,
    screen_rect,
    windows_locked,
)
from .aircontrol_loop import AirLoop
from .aircursor import AirCursor
from .airgestures import FistHold, Gestures, Rect, Smoother

log = logging.getLogger(__name__)

MODES = ("off", "warming", "active", "nohand", "paused")
STOP_JOIN_SECONDS = 1.0


class AirControl(AirLoop):
    """See the module docstring. `should_run()` returns a stop reason, or None to keep going; `on_change(mode,
    reason)` is called from the worker thread on every mode change (the skill hops it onto the event loop)."""

    def __init__(self, camera_index: int, model: Path, desktop: Rect, should_run: Callable[[], str | None],
                 on_change: Callable[[str, str], None], *, opener: Opener | None = None, mouse: Any = None,
                 cursor: Any = None, locked: Callable[[], bool] | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.camera_index, self.model, self.desktop = camera_index, model, desktop
        self.should_run, self.on_change = should_run, on_change
        self._opener = opener or open_real
        self._mouse = mouse or winput
        self._cursor = cursor if cursor is not None else AirCursor()
        self._locked = locked or windows_locked
        self._clock = clock
        self._lock = threading.Lock()  # guards _paused and _reason, set by both the worker and the voice commands
        self._mode_lock = threading.RLock()  # a mode change and its report happen together, so "off" is always last
        self._stop = threading.Event()
        self._armed = threading.Event()
        self._paused = False
        self._reason = ""
        self._mode = "off"
        self._thread: threading.Thread | None = None
        self._camera: Camera | None = None
        self._hands: HandModel | None = None
        self._smoother = Smoother()
        self._gestures = Gestures(screen_width=max(desktop.width, 1))
        self._fist = FistHold()
        self._last_hand = 0.0
        self._last_lock_check = 0.0
        self.wall: Any = None  # a wall_mode.WallMode while "calibrate the wall" is on (#2166), else None

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        """Open the camera and the model, then start the worker (mode "warming"; the mouse is not touched yet).
        Raises AirSetupError before any thread runs. Blocking: call it from a thread, not the event loop."""
        if self.running:
            raise RuntimeError("Air Control is already running")
        self._camera, self._hands = self._opener(self.camera_index, self.model)
        self._stop.clear()
        self._armed.clear()
        self._paused = False
        self._reason = ""
        self._smoother.reset()
        self._gestures.reset()
        self._fist = FistHold()
        self._last_hand = self._last_lock_check = self._clock()
        self._set_mode("warming")
        self._thread = threading.Thread(target=self._run, name="air-control", daemon=True)
        self._thread.start()

    def arm(self) -> None:
        """From now on the worker may move the mouse. Call it only after the announcement has been spoken."""
        self._last_hand = self._clock()
        self._armed.set()
        with self._mode_lock:  # a stop racing this must not be followed by an "active" the face would keep showing
            if self._mode == "warming" and not self._stop.is_set():
                self._set_mode("active")

    def set_paused(self, paused: bool) -> None:
        with self._lock:
            self._paused = paused
            self._fist = FistHold()  # a fist already held when resuming doesn't pause again at once
        self._last_hand = self._clock()

    def stop(self, reason: str, timeout: float = STOP_JOIN_SECONDS) -> None:
        """Stop within about one frame and release the camera. Safe to call twice, or from any thread."""
        with self._lock:
            self._reason = self._reason or reason
        self._stop.set()
        wall, self.wall = self.wall, None
        if wall is not None:
            wall.close()  # the calibration screen goes with Air Control
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout)

    def _set_mode(self, mode: str, reason: str = "") -> None:
        with self._mode_lock:
            if mode == self._mode:
                return
            self._mode = mode
            self._notify(mode, reason)

    def _notify(self, mode: str, reason: str) -> None:
        try:
            self.on_change(mode, reason)
        except Exception as exc:  # the skill's callback must never kill the worker
            log.warning("Air Control's change callback failed (%s)", type(exc).__name__)

    def _finish(self, camera: Camera, hands: HandModel) -> None:
        for release in (camera.release, hands.close, self._stop_cursor):
            try:
                release()
            except Exception as exc:
                log.warning("Air Control couldn't release a device (%s)", type(exc).__name__)
        with self._lock:
            reason = self._reason or "stopped"
        with self._mode_lock:
            self._mode = "off"
            self._notify("off", reason)
