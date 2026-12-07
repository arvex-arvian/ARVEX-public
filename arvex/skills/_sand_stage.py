"""The overlay windows of the sand show (#1719 part C1): one borderless, black, topmost window per route screen
this PC has, each with a canvas. Used by the overlay child only (`_sand_main`), never inside ARVEX.

The windows never take focus and stay off the taskbar (`WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW`), so a reply, the
console or a confirm card keeps the keyboard. `close()` destroys every window and never raises; the child calls it
in a `finally`, and if the child dies Windows removes the windows with it. The tkinter module is passed in, so
tests use a fake one and never open a real window.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable
from typing import Any

from ._sand_route import Rect

log = logging.getLogger("arvex.room_show")

GWL_EXSTYLE = -20
WS_EX_TOPMOST, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x00000008, 0x00000080, 0x08000000
SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
BELOW_NORMAL_PRIORITY_CLASS = 0x00004000


class Stage:
    """The windows start hidden; `show` puts one up only while the sand is on its screen (`SandModel.span`)."""

    def __init__(self, rects: dict[str, Rect], tk: Any, no_focus: Callable[[Any], None] | None = None,
                 set_shown: Callable[[Any, bool], None] | None = None) -> None:
        self.root = tk.Tk()
        self.root.withdraw()
        self.windows: list[Any] = []
        self.canvases: dict[str, Any] = {}
        self.shown: dict[str, bool] = {}
        self._by_id: dict[str, Any] = {}
        self.closed = False
        no_focus = no_focus or no_activate
        self._set_shown = set_shown or show_no_activate
        try:
            for sid, (x, y, w, h) in rects.items():
                win = tk.Toplevel(self.root)
                self.windows.append(win)
                self._by_id[sid] = win
                win.configure(bg="black", cursor="none")
                win.overrideredirect(True)  # no frame: the exact geometry stays on its own monitor
                win.geometry(f"{w}x{h}+{x}+{y}")
                win.attributes("-topmost", True)
                canvas = tk.Canvas(win, width=w, height=h, bg="black", highlightthickness=0, bd=0, cursor="none")
                canvas.pack(fill="both", expand=True)
                self.canvases[sid] = canvas
                win.update_idletasks()
                no_focus(win)
                self._set_shown(win, False)
                self.shown[sid] = False
        except BaseException:
            self.close()  # half-opened windows never stay up
            raise

    def show(self, sid: str, on: bool) -> None:
        """Put `sid`'s window up or take it down; nothing when it already is, or the stage is closed."""
        if self.closed or sid not in self._by_id or self.shown.get(sid) == on:
            return
        self._set_shown(self._by_id[sid], on)
        self.shown[sid] = on

    def after(self, ms: int, fn: Callable[[], None]) -> None:
        self.root.after(ms, fn)

    def paint(self) -> None:
        self.root.update_idletasks()

    def mainloop(self) -> None:
        self.root.mainloop()

    def quit(self) -> None:
        self.root.quit()

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        for win in [*self.windows, self.root]:
            try:
                win.destroy()
            except Exception as exc:  # a window already gone; the rest must still close
                log.debug("Room show: a window would not close (%s)", type(exc).__name__)
        self.windows.clear()
        self.canvases.clear()
        self._by_id.clear()


def no_activate(win: Any) -> None:
    """Keep a window from taking focus or showing on the taskbar. Windows only; elsewhere nothing to do."""
    if sys.platform != "win32":
        return
    import ctypes

    user32 = ctypes.windll.user32
    hwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()
    style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST)


def show_no_activate(win: Any, on: bool) -> None:
    """Show or hide a window. On Windows `SW_SHOWNOACTIVATE`, so showing it never takes the keyboard (tkinter's
    `deiconify` would activate it); elsewhere tkinter's own calls."""
    if sys.platform != "win32":
        if on:
            win.deiconify()
        else:
            win.withdraw()
        return
    import ctypes

    user32 = ctypes.windll.user32
    hwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()
    user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE if on else SW_HIDE)


def esc_down() -> bool:
    """Esc held anywhere on the PC (the overlay never has focus, so it can't get the key itself)."""
    if sys.platform != "win32":
        return False
    import ctypes

    return bool(ctypes.windll.user32.GetAsyncKeyState(0x1B) & 0x8000)


def below_normal() -> None:
    """Drop this process to below-normal priority once its windows are up, so the drawing never slows the mic or
    the speech-to-text. Windows only."""
    if sys.platform != "win32":
        return
    import ctypes

    kernel32 = ctypes.windll.kernel32
    if not kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), BELOW_NORMAL_PRIORITY_CLASS):
        log.debug("Room show: couldn't lower the sand's priority")


def fine_timer() -> None:
    """Ask Windows for 1 ms timers, so a 60 fps loop is not rounded to 15.6 ms steps."""
    if sys.platform != "win32":
        return
    import ctypes

    try:
        ctypes.windll.winmm.timeBeginPeriod(1)
    except (AttributeError, OSError):
        pass
