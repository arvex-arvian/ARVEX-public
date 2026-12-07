"""Bring ARVEX's own windows to the front (#1961/#1976 review by Dilshan: "after wake other windows came on top").

The face ("ARVEX") and side screens ("ARVEX screen N") are separate processes (`appwindow.py`), so the main process
finds them by title. During a room show they are made topmost, so nothing covers the sand; when it ends they drop
back to normal but stay in front, so Dilshan's own windows can still go over them afterwards. Windows only; a
no-op elsewhere and when a call fails.
"""

from __future__ import annotations

import logging
import sys
import time

log = logging.getLogger("arvex")

_TOPMOST, _NOTOPMOST, _TOP = -1, -2, 0
_FLAGS = 0x0001 | 0x0002 | 0x0010 | 0x0040  # SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE | SWP_SHOWWINDOW


def _is_arvex(title: str) -> bool:
    return title == "ARVEX" or title.startswith("ARVEX screen ")


def arvex_windows() -> list[int]:
    if sys.platform != "win32":
        return []
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _param):
        if user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(64)
            user32.GetWindowTextW(hwnd, buf, 64)
            if _is_arvex(buf.value):
                found.append(hwnd)
        return True

    user32.EnumWindows(each, 0)
    return found


def used_here() -> bool:
    """A key or mouse button was pressed on this PC since the last call (moving the mouse doesn't count)."""
    if sys.platform != "win32":
        return False
    import ctypes

    state = ctypes.WinDLL("user32").GetAsyncKeyState
    state.restype = ctypes.c_short
    return any([state(vk) & 0x8001 for vk in range(1, 255)])  # a list: every key's "since last call" bit is read


_last_use = float("-inf")


def used_since(when: float) -> bool:
    """A key or click on this PC after `when` (time.monotonic()). Two watchers can ask: what one sees, both know."""
    global _last_use
    if used_here():
        _last_use = time.monotonic()
    return _last_use > when


def _set_window_pos():
    """user32.SetWindowPos with its real types. Untyped, HWND_TOPMOST (-1) went over as a 32-bit int, so Windows
    refused every call (error 1400) and the log still said "pinned" (Dilshan, 24 Nov)."""
    import ctypes
    from ctypes import wintypes

    call = ctypes.WinDLL("user32", use_last_error=True).SetWindowPos
    call.argtypes = [wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT]
    call.restype = wintypes.BOOL

    def place(hwnd: int, after: int) -> int:
        """0 when Windows did it, else its error code."""
        return 0 if call(hwnd, after, 0, 0, 0, 0, _FLAGS) else (ctypes.get_last_error() or -1)

    return place


def bring_to_front(topmost: bool) -> int:
    """Raise every ARVEX window; `topmost` pins them over everything until called again with False. Returns how many
    windows Windows really moved."""
    windows = arvex_windows()
    if not windows:
        log.info("Room show: no ARVEX windows found to keep on top")
        return 0
    moved = 0
    try:
        import ctypes

        user32 = ctypes.windll.user32
        place = _set_window_pos()
        for hwnd in windows:
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            error = place(hwnd, _TOPMOST if topmost else _NOTOPMOST)
            if error == 0 and not topmost:
                error = place(hwnd, _TOP)  # still in front, no longer pinned
            if error:
                log.warning("Couldn't %s an ARVEX window (Windows error %d)", "pin" if topmost else "unpin", error)
            else:
                moved += 1
    except (OSError, AttributeError) as exc:
        log.info("Couldn't bring ARVEX's windows to the front (%s)", type(exc).__name__)
        return 0
    if moved:
        log.info("Room show: %d ARVEX windows %s", moved, "pinned on top" if topmost else "unpinned, kept in front")
    return moved
