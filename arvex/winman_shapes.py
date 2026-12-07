"""The shapes `arvex.winman` works with: a rectangle and a window (moved out of winman.py, #1733).

Import them from `arvex.winman`, which re-exports them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Side = Literal["left", "right"]


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    right: int
    bottom: int  # physical pixels (the process is per-monitor DPI aware)

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top


@dataclass(frozen=True)
class Window:
    handle: int
    exe: str  # full path; a Store app's real program, like foreground_exe()
    title: str = ""  # matching and own-window checks only
    minimised: bool = False
    maximised: bool = False
    rect: Rect = Rect(0, 0, 0, 0)  # the visible frame
    work_area: Rect = Rect(0, 0, 0, 0)  # the window's monitor, taskbar left out
    own: bool = False  # the ARVEX face or a side screen


def frame_adjust(target: Rect, window_rect: Rect, frame_rect: Rect) -> Rect:
    """The GetWindowRect to ask for so the visible frame lands on `target` (Windows adds an invisible border)."""
    return Rect(target.left - (frame_rect.left - window_rect.left), target.top - (frame_rect.top - window_rect.top),
                target.right + (window_rect.right - frame_rect.right),
                target.bottom + (window_rect.bottom - frame_rect.bottom))
