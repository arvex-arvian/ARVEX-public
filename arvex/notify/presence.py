"""Is Dilshan at the PC? Combines Windows keyboard/mouse idle time and the lock screen with
how long ago ARVEX last heard him.

It reads only how long ago the last input was and whether the session is locked. It never
sees what was typed or which window is open. Off Windows, or if the reading fails, it uses
the heard-only rule alone.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable

log = logging.getLogger(__name__)

_DESKTOP_SWITCHDESKTOP = 0x0100


def windows_idle_seconds() -> float:
    """Seconds since the last keyboard or mouse input on this Windows session."""
    import ctypes
    from ctypes import wintypes

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    info = LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(LASTINPUTINFO)
    windll = ctypes.windll  # type: ignore[attr-defined]
    if not windll.user32.GetLastInputInfo(ctypes.byref(info)):
        raise OSError("GetLastInputInfo failed")
    ticks = windll.kernel32.GetTickCount() & 0xFFFFFFFF
    return ((ticks - info.dwTime) & 0xFFFFFFFF) / 1000.0  # the tick count wraps every 49 days


def windows_locked() -> bool:
    """True when the lock screen (or another secure desktop) has the input desktop."""
    import ctypes

    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    user32.OpenInputDesktop.restype = ctypes.c_void_p
    user32.SwitchDesktop.argtypes = [ctypes.c_void_p]
    user32.CloseDesktop.argtypes = [ctypes.c_void_p]
    desktop = user32.OpenInputDesktop(0, False, _DESKTOP_SWITCHDESKTOP)
    if not desktop:
        return True  # the lock screen refuses us access to its desktop
    try:
        return not user32.SwitchDesktop(desktop)
    finally:
        user32.CloseDesktop(desktop)


class Presence:
    """Seconds since Dilshan was last at the PC, or None when he is away."""

    def __init__(
        self,
        heard: Callable[[], float | None],
        idle: Callable[[], float] | None = None,
        locked: Callable[[], bool] | None = None,
    ) -> None:
        if idle is None and locked is None and sys.platform == "win32":
            idle, locked = windows_idle_seconds, windows_locked
        self._heard = heard
        self._idle = idle
        self._locked = locked
        self._fallback_logged = False

    def locked(self) -> bool:
        """True when the screen is known to be locked. False if unknown."""
        if self._locked is None:
            return False
        try:
            return bool(self._locked())
        except Exception:
            self._note_fallback()
            return False

    def seconds_since_present(self) -> float | None:
        """Smaller of the input idle time and the time since ARVEX heard him; None if locked."""
        if self.locked():
            return None
        heard = self._heard()
        idle = None
        if self._idle is not None:
            try:
                idle = float(self._idle())
            except Exception:
                self._note_fallback()
        candidates = [s for s in (heard, idle) if s is not None]
        return min(candidates) if candidates else None

    def at_pc(self, window: float) -> bool:
        seconds = self.seconds_since_present()
        return seconds is not None and seconds < window

    def _note_fallback(self) -> None:
        if not self._fallback_logged:
            self._fallback_logged = True
            log.info("Could not read Windows idle time or lock state; using what ARVEX heard only.")
