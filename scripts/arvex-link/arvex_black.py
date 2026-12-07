"""Black at the click: every monitor of this PC goes black while ARVEX loads behind it. Standard library only.

    pythonw arvex_black.py on     black on every monitor, until ARVEX writes the stop file (its own black or sand is up)
    pythonw arvex_black.py off    write the stop file now

It always ends by itself: on the stop file, after MAX_S seconds, or when Esc is pressed twice within a second. It sends
nothing over the network and never touches the desk, the lights or ARVEX. A second copy does nothing.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import sys
import time
import tkinter as tk
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from arvex_link_wire import stop_file  # noqa: E402 - sits next to this file

STOP_FILE = stop_file()
MAX_S = float(os.environ.get("ARVEX_START_BLACK_MAX", "180"))
ESC_TWICE_S = 1.0
POLL_MS = 50
MUTEX = "ARVEX_start_black"
VK_ESCAPE = 0x1B


def monitors() -> list[tuple[int, int, int, int]]:
    out: list[tuple[int, int, int, int]] = []
    proc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HMONITOR, wt.HDC, ctypes.POINTER(wt.RECT), wt.LPARAM)

    def cb(_m, _dc, rect, _lp):
        r = rect.contents
        out.append((r.left, r.top, r.right - r.left, r.bottom - r.top))
        return True

    ctypes.windll.user32.EnumDisplayMonitors(None, None, proc(cb), 0)
    return out


def alone() -> bool:
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW(None, False, MUTEX)
    return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS


def on(rects: list[tuple[int, int, int, int]] | None = None) -> str:
    """Black until it ends; returns why it ended."""
    STOP_FILE.unlink(missing_ok=True)  # an old stop must not end this start
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        pass
    root = tk.Tk()
    root.withdraw()
    wins = []
    for x, y, w, h in rects if rects is not None else monitors():
        win = tk.Toplevel(root, bg="black", cursor="none")
        win.overrideredirect(True)
        win.geometry(f"{w}x{h}+{x}+{y}")
        win.attributes("-topmost", True)
        wins.append(win)
    began = time.monotonic()
    state = {"why": "", "esc_down": False, "esc_at": -10.0}

    def poll() -> None:
        now = time.monotonic()
        down = bool(ctypes.windll.user32.GetAsyncKeyState(VK_ESCAPE) & 0x8000)
        if down and not state["esc_down"]:
            if now - state["esc_at"] <= ESC_TWICE_S:
                state["why"] = "esc"
            state["esc_at"] = now
        state["esc_down"] = down
        if STOP_FILE.exists():
            state["why"] = "stop"
        elif now - began > MAX_S:
            state["why"] = "time"
        if state["why"]:
            root.quit()
            return
        root.after(POLL_MS, poll)

    root.after(POLL_MS, poll)
    try:
        root.mainloop()
    finally:
        root.destroy()
        STOP_FILE.unlink(missing_ok=True)
    return state["why"]


if __name__ == "__main__":
    if sys.argv[1:] == ["off"]:
        STOP_FILE.write_text("stop")
    elif alone():
        print(on())
