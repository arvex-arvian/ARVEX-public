"""The Air Control face cursor (#1211): a glowing ARVEX dot, and a ring while Dilshan pinches.

A small native layered window (`WS_EX_LAYERED | TRANSPARENT | TOOLWINDOW | NOACTIVATE | TOPMOST`) on its own
thread follows the real cursor, so it never trails. It is click-through, takes no focus and is not in the
taskbar or Alt+Tab. It does no tracking and never opens the camera: Air Control's loop (#1209) only tells it
the look (`AirState`) through `AirCursor.update`. Off means no window and no thread.

Everything that decides what is drawn (`look_for`, `LookTracker`, `render_sprite`) is plain Python and numpy,
so it is tested on any OS. The Win32 part (`_Win32Overlay`) imports `ctypes.windll` lazily and only runs on
Windows. Cursor positions are never logged.
"""

from __future__ import annotations

import logging
import sys
import threading
from collections.abc import Callable
from typing import Protocol

# The look, the sprites and the Win32 window moved to aircursor_<part>.py in #1728; every name other code
# imports is re-exported here. `_default_overlay` stays here and reads `sys.platform` (tests patch it).
from .aircursor_look import (  # noqa: F401
    AIR_CURSOR,
    DEFAULT_SCALE,
    EASE_STEPS,
    FADE_STEPS,
    MIX_STEPS,
    SCALES,
    TICK_MS,
    AirState,
    Frame,
    Look,
    LookTracker,
    look_for,
)
from .aircursor_sprite import nearest_scale, render_sprite, sprite_bytes  # noqa: F401
from .aircursor_win32 import _Win32Overlay

log = logging.getLogger(__name__)


# ---- the window ----

class Overlay(Protocol):
    """The window part. `run` blocks on the overlay thread until `close`; tests use a fake."""

    def run(self, get_state: Callable[[], AirState | None], ready: threading.Event) -> bool: ...

    def wake(self) -> None: ...  # thread-safe: look at the state now

    def close(self) -> None: ...  # thread-safe: destroy the window and end `run`


class AirCursor:
    """Starts, feeds and stops the overlay. Off means `stop()` has run: no window, no thread."""

    JOIN_S = 0.5
    READY_S = 1.0

    def __init__(self, overlay_factory: Callable[[], Overlay | None] | None = None) -> None:
        self._factory = overlay_factory or _default_overlay
        self._lock = threading.Lock()  # state and handles only, so update() never waits long
        self._lifecycle = threading.Lock()  # serialises start() and stop(), which wait on the window thread
        self._state: AirState | None = None
        self._overlay: Overlay | None = None
        self._thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        """Open the overlay. False (and one log line) if it can't be drawn here; Air Control carries on."""
        with self._lifecycle:
            if self.running:
                return True
            try:
                overlay = self._factory()
            except Exception as exc:  # noqa: BLE001 - an optional feature never stops ARVEX
                log.warning("Air cursor is off: %s", type(exc).__name__)
                return False
            if overlay is None:
                log.info("Air cursor is off: it needs Windows")
                return False
            ready = threading.Event()
            result: list[bool] = []

            def work() -> None:
                try:
                    result.append(overlay.run(self._latest, ready))
                except Exception as exc:  # noqa: BLE001
                    log.warning("Air cursor stopped: %s", type(exc).__name__)
                    result.append(False)
                finally:
                    ready.set()

            thread = threading.Thread(target=work, name="air-cursor", daemon=True)
            thread.start()
            if not ready.wait(self.READY_S) or (result and not result[0]):
                overlay.close()
                thread.join(self.JOIN_S)
                log.warning("Air cursor is off: the overlay window did not open")
                return False
            with self._lock:
                self._overlay, self._thread = overlay, thread
            return True

    def update(self, state: AirState | None) -> None:
        """Thread-safe and never blocks: the latest state wins."""
        with self._lock:
            self._state = state
            overlay = self._overlay
        if overlay is not None:
            try:
                overlay.wake()
            except Exception as exc:  # noqa: BLE001
                log.debug("Air cursor wake failed: %s", type(exc).__name__)

    def stop(self) -> None:
        with self._lifecycle:
            with self._lock:
                overlay, thread = self._overlay, self._thread
                self._overlay = self._thread = None
                self._state = None
            if overlay is not None:
                try:
                    overlay.close()
                except Exception as exc:  # noqa: BLE001
                    log.debug("Air cursor close failed: %s", type(exc).__name__)
            if thread is not None:
                thread.join(self.JOIN_S)

    def _latest(self) -> AirState | None:
        with self._lock:
            return self._state


def _default_overlay() -> Overlay | None:
    return _Win32Overlay() if sys.platform == "win32" else None
