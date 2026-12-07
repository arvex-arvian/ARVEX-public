"""Windows on the desk (#69): list them, bring one to the front, minimise, restore, maximise, snap to a half.

`WindowManager` is the small adapter the windows skill uses; #238 adds moving a window to another monitor
(`work_area_at`, `moved_rect`, `screen_of`).
`RealWindowManager` makes the Win32 calls through `ctypes`, imported lazily, so the rest is tested on any OS
with a fake. Window titles are only used to match and to leave ARVEX's own windows out: they are never logged,
spoken or sent to Claude.

`Rect`, `Window` and `frame_adjust` live in `winman_shapes.py`, `RealWindowManager` in `winman_win32.py` (#1733);
both are re-exported here, so `from arvex.winman import ...` keeps working.
"""

from __future__ import annotations

import ntpath
import sys
from typing import Protocol

from .winman_shapes import Rect, Side, Window, frame_adjust
from .winman_win32 import RealWindowManager

__all__ = [
    "RealWindowManager", "Rect", "Side", "UnavailableWindowManager", "Window", "WindowManager", "exe_of",
    "frame_adjust", "half", "make_window_manager", "moved_rect", "screen_of", "target_front",
]


class WindowManager(Protocol):
    available: bool

    def windows(self) -> list[Window]: ...  # Alt-Tab windows, front first

    def front(self) -> Window | None: ...

    def focus(self, handle: int) -> bool: ...  # restore if minimised, then to the front; True if it is now in front

    def minimise(self, handle: int) -> None: ...

    def restore(self, handle: int) -> None: ...

    def maximise(self, handle: int) -> None: ...

    def place(self, handle: int, rect: Rect) -> None: ...  # un-maximise, then set the visible frame to rect

    def exists_minimised(self, handle: int) -> bool: ...  # still a window, and still minimised

    def work_area_at(self, x: int, y: int) -> Rect: ...  # the work area of the monitor at that point (#238)


def half(work: Rect, side: Side) -> Rect:
    """The left or right half of a monitor's work area (an odd pixel goes to the right half)."""
    mid = work.left + work.width // 2
    return Rect(work.left, work.top, mid, work.bottom) if side == "left" else Rect(mid, work.top, work.right,
                                                                                  work.bottom)


def moved_rect(rect: Rect, source: Rect, target: Rect) -> Rect:
    """`rect` moved from the `source` work area to `target`: the same size when it fits (else shrunk to fit), at
    the same relative spot, and always wholly on the target."""
    width, height = min(rect.width, target.width), min(rect.height, target.height)
    room_x, room_y = source.width - rect.width, source.height - rect.height
    share_x = (rect.left - source.left) / room_x if room_x > 0 else 0.5
    share_y = (rect.top - source.top) / room_y if room_y > 0 else 0.5
    left = target.left + round(min(max(share_x, 0.0), 1.0) * (target.width - width))
    top = target.top + round(min(max(share_y, 0.0), 1.0) * (target.height - height))
    return Rect(left, top, left + width, top + height)


def screen_of(rect: Rect, screens: list) -> object | None:
    """The monitor (anything with x, y, width, height) that holds most of `rect`, or None if it is on none."""
    def overlap(m) -> int:
        w = min(rect.right, m.x + m.width) - max(rect.left, m.x)
        h = min(rect.bottom, m.y + m.height) - max(rect.top, m.y)
        return max(w, 0) * max(h, 0)

    best = max(screens, key=overlap, default=None)
    return best if best is not None and overlap(best) > 0 else None


def target_front(windows: list[Window]) -> Window | None:
    """The window Dilshan was using: the first one that isn't ARVEX's own."""
    return next((w for w in windows if not w.own), None)


def exe_of(window: Window) -> str:
    return ntpath.basename(window.exe).lower()


class UnavailableWindowManager:
    """Off Windows: nothing to arrange."""

    available = False

    def windows(self) -> list[Window]:
        return []

    def front(self) -> Window | None:
        return None

    def focus(self, handle: int) -> bool:
        return False

    def minimise(self, handle: int) -> None:
        raise OSError("no windows here")

    restore = maximise = minimise

    def place(self, handle: int, rect: Rect) -> None:
        raise OSError("no windows here")

    def exists_minimised(self, handle: int) -> bool:
        return False

    def work_area_at(self, x: int, y: int) -> Rect:
        raise OSError("no windows here")


def make_window_manager() -> WindowManager:
    return RealWindowManager() if sys.platform == "win32" else UnavailableWindowManager()
