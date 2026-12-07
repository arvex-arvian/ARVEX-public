"""The Windows side of `handover.py` (#1037): how long the desk has been still, the cursor and the front window.

ctypes is imported inside each call, so Linux can import this file; only Windows ever calls them. Nothing here sends
input: ARVEX's own clicks and keys go through `winput.py` as before.
"""

from __future__ import annotations

import logging
import sys

log = logging.getLogger(__name__)


class WindowsDesktop:  # pragma: no cover  (Windows only; needs a real desktop)
    def idle_seconds(self) -> float:
        from arvex.notify.presence import windows_idle_seconds  # masks the 49-day tick wrap

        try:
            return windows_idle_seconds()
        except OSError:
            return 0.0  # unknown: treat him as just moved, so ARVEX waits or asks

    def cursor(self) -> tuple[int, int]:
        import ctypes
        from ctypes import wintypes

        point = wintypes.POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(point))
        return point.x, point.y

    def set_cursor(self, at: tuple[int, int]) -> None:
        import ctypes

        ctypes.windll.user32.SetCursorPos(int(at[0]), int(at[1]))

    def foreground(self) -> int:
        import ctypes

        return int(ctypes.windll.user32.GetForegroundWindow() or 0)

    def set_foreground(self, hwnd: int) -> None:
        import ctypes

        if hwnd and ctypes.windll.user32.IsWindow(hwnd) and not ctypes.windll.user32.SetForegroundWindow(hwnd):
            log.warning("Windows refused to give focus back to his window")


def desktop() -> WindowsDesktop | None:
    """The real desktop on Windows, else None (no handover is possible, so the step must not run)."""
    return WindowsDesktop() if sys.platform == "win32" else None
