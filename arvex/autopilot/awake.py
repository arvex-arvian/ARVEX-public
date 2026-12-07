"""Keep the PC awake while the autopilot is on (#978).

Windows' SetThreadExecutionState with ES_SYSTEM_REQUIRED (and not ES_DISPLAY_REQUIRED), so the PC doesn't
sleep but the screens can still turn off. The request belongs to the thread that made it, so `hold()` and
`release()` are called from ARVEX's event loop thread, and Windows drops it on its own when ARVEX exits.
On other systems both do nothing and return False, so tests and Linux CI run as usual.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable

log = logging.getLogger(__name__)

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


def _set_state(flags: int) -> bool:
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        return bool(ctypes.windll.kernel32.SetThreadExecutionState(flags))
    except (OSError, AttributeError) as exc:
        log.warning("Could not change the PC's sleep setting (%s).", type(exc).__name__)
        return False


class StayAwake:
    """Asks Windows not to sleep while held. Holding twice or releasing twice is harmless."""

    def __init__(self, set_state: Callable[[int], bool] | None = None) -> None:
        self._own = set_state  # a test passes a fake; None looks up _set_state at call time
        self.held = False

    def _set_state(self, flags: int) -> bool:
        return (self._own or _set_state)(flags)

    def hold(self) -> bool:
        """Ask Windows not to sleep. True when Windows took the request."""
        if self.held:
            return True
        self.held = self._set_state(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
        if self.held:
            log.info("Autopilot: the PC stays awake while it's on (the screens can still turn off).")
        return self.held

    def release(self) -> None:
        """Let Windows sleep again by its own settings."""
        if not self.held:
            return
        self.held = False
        self._set_state(ES_CONTINUOUS)
        log.info("Autopilot: the PC may sleep again.")
