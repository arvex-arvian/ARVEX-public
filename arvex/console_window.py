"""The console window itself on Windows: maximise it on a screen, or minimise it (moved out of console.py, #1733).

`arvex.console` imports these, and its tests patch them there (`console._maximise_on`, `console._minimise`).
"""

from __future__ import annotations

import sys


def _maximise_on(monitor) -> bool:
    """Move the console window (or the Windows Terminal window holding it) onto `monitor` and maximise it."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        kernel32.GetConsoleWindow.restype = wintypes.HWND
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetAncestor.restype = wintypes.HWND
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND] + [ctypes.c_int] * 4 + [wintypes.UINT]
        console = kernel32.GetConsoleWindow()
        if not console:
            return False
        # Under Windows Terminal the console window is hidden and owned by the terminal's own window.
        window = user32.GetAncestor(console, 3) or console  # GA_ROOTOWNER
        user32.ShowWindow(window, 9)  # SW_RESTORE: a maximised window won't move
        width, height = max(200, monitor.width // 2), max(200, monitor.height // 2)
        moved = user32.SetWindowPos(window, None, monitor.x + monitor.width // 4, monitor.y + monitor.height // 4,
                                    width, height, 0x0014)  # SWP_NOZORDER | SWP_NOACTIVATE
        user32.ShowWindow(window, 3)  # SW_MAXIMIZE fills the screen the window is on
        return bool(moved)
    except (AttributeError, OSError):
        return False


def _console_window():
    """This console's top window (Windows Terminal's own window when it hosts the console), or None."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        kernel32.GetConsoleWindow.restype = wintypes.HWND
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetAncestor.restype = wintypes.HWND
        console = kernel32.GetConsoleWindow()
        return (user32.GetAncestor(console, 3) or console) if console else None  # GA_ROOTOWNER
    except (AttributeError, OSError):
        return None


def _minimise() -> bool:
    window = _console_window()
    if window is None:
        return False
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.ShowWindow(window, 6)  # SW_MINIMIZE
        return True
    except (AttributeError, OSError):
        return False
