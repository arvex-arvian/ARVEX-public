"""The black windows of game mode (#1944), for the warm helper only (`_black_main`), never inside ARVEX.

Each window is the room show's kind (`_sand_stage`): black, borderless, topmost, never takes focus and stays off
the taskbar, so the screen that is left alone keeps the keyboard. A window is made the first time its rect is
shown and kept hidden after, so the next "game mode" only shows it. The tkinter module is passed in, so tests use a
fake one and never open a real window.
"""

from __future__ import annotations

import contextlib
import time
from collections.abc import Callable
from typing import Any

from ._sand_route import Rect
from ._sand_stage import no_activate, show_no_activate

FADE_STEP_MS = 40


class Blackout:
    """One black window per rect; `show` puts up exactly the given rects and takes the others down."""

    def __init__(self, tk: Any, no_focus: Callable[[Any], None] = no_activate,
                 set_shown: Callable[[Any, bool], None] = show_no_activate,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.tk, self._no_focus, self._set_shown, self._clock = tk, no_focus, set_shown, clock
        self._fading: set[Rect] = set()  # windows on their way from clear to black
        self._fade_from = self._fade_s = 0.0
        self._stepping = False
        self.root = tk.Tk()
        self.root.withdraw()
        self.windows: dict[Rect, Any] = {}
        self.up: set[Rect] = set()

    def show(self, rects: list[Rect], fade_ms: int = 0) -> int:
        """Windows on `rects` only; how many are up. With `fade_ms` a window not up yet goes slowly from clear to
        black (Dilshan's sleep); one already up stays black, and a show without a fade makes all of them black."""
        fresh = {r for r in rects if r not in self.up} if fade_ms > 0 else set()
        for rect in [r for r in self.up if r not in rects]:
            self._set(rect, False)
        for rect in rects:
            if rect not in self.windows:
                self.windows[rect] = self._make(rect)
            if rect in fresh:
                self._alpha(rect, 0.0)
            elif fade_ms <= 0:
                self._alpha(rect, 1.0)
            self._set(rect, True)
            self.windows[rect].attributes("-topmost", True)  # back on top of anything that went up meanwhile
        self.root.update_idletasks()
        if fade_ms <= 0:
            self._fading.clear()
        elif fresh:
            self._fading, self._fade_from, self._fade_s = fresh, self._clock(), fade_ms / 1000
            if not self._stepping:
                self._stepping = True
                self.root.after(FADE_STEP_MS, self.fade_step)
        return len(self.up)

    def fade_step(self) -> None:
        """One step of the fade; asks for the next one until every window is fully black."""
        part = min(1.0, (self._clock() - self._fade_from) / self._fade_s) if self._fading else 1.0
        for rect in self._fading & self.up:
            self._alpha(rect, part)
        if part >= 1.0:
            self._fading, self._stepping = set(), False
        else:
            self.root.after(FADE_STEP_MS, self.fade_step)

    def _alpha(self, rect: Rect, value: float) -> None:
        self.windows[rect].attributes("-alpha", value)

    def hide(self) -> None:
        self._fading = set()
        for rect in list(self.up):
            self._set(rect, False)
        self.root.update_idletasks()

    def close(self) -> None:
        """Destroy every window; never raises."""
        for win in [*self.windows.values(), self.root]:
            try:
                win.destroy()
            except Exception:  # a window already gone; the rest must still close
                pass
        self.windows.clear()
        self.up.clear()

    def _make(self, rect: Rect) -> Any:
        x, y, w, h = rect
        win = self.tk.Toplevel(self.root)
        try:
            win.configure(bg="black", cursor="none")
            win.overrideredirect(True)  # no frame: the exact geometry stays on its own monitor
            win.geometry(f"{w}x{h}+{x}+{y}")
            win.attributes("-topmost", True)
            win.update_idletasks()
            self._no_focus(win)
            self._set_shown(win, False)
        except BaseException:
            with contextlib.suppress(Exception):
                win.destroy()  # a half-made window never stays up
            raise
        return win

    def _set(self, rect: Rect, on: bool) -> None:
        self._set_shown(self.windows[rect], on)
        (self.up.add if on else self.up.discard)(rect)
