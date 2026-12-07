"""The Windows SendInput structs, in one place so the layout is written once (media keys, keyboard, Air Control mouse).

ctypes is imported inside the functions, so Linux can import this file; only Windows ever calls them.
"""

from __future__ import annotations

import sys

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
INPUT_KEYBOARD = 1
INPUT_MOUSE = 0
MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0002, 0x0004
MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP = 0x0008, 0x0010


def input_types():
    """(INPUT, KEYBDINPUT, Union) ctypes classes sized as Windows expects."""
    import ctypes
    from ctypes import wintypes

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class MOUSEINPUT(ctypes.Structure):  # makes the union as big as Windows expects
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class Union(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", Union)]

    return INPUT, KEYBDINPUT, Union


def send_keys(events: list[tuple[int, int, int]]) -> bool:
    """Send (vk, scan, flags) key events as ONE SendInput batch. False if Windows took fewer (e.g. UIPI)."""
    import ctypes

    INPUT, KEYBDINPUT, Union = input_types()
    batch = (INPUT * len(events))(*(INPUT(INPUT_KEYBOARD, Union(ki=KEYBDINPUT(vk, scan, flags, 0, 0)))
                                    for vk, scan, flags in events))
    return ctypes.windll.user32.SendInput(len(events), batch, ctypes.sizeof(INPUT)) == len(events)


def click_flags(right: bool = False) -> tuple[int, int]:
    """The (button down, button up) flags of one click."""
    return (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP) if right else (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP)


def move_mouse(x: float, y: float) -> bool:
    """Put the cursor at physical pixel (x, y). False off Windows, or when Windows refuses (the secure desktop)."""
    if sys.platform != "win32":
        return False
    import ctypes

    return bool(ctypes.windll.user32.SetCursorPos(int(round(x)), int(round(y))))


def click(right: bool = False) -> bool:
    """One click at the cursor. Button down and up go in ONE SendInput batch, so a button can never stay held,
    even if ARVEX is stopped or crashes right after. False off Windows, or if Windows took fewer than both."""
    if sys.platform != "win32":
        return False
    import ctypes

    INPUT, _, Union = input_types()
    MOUSEINPUT = dict(Union._fields_)["mi"]
    events = [INPUT(INPUT_MOUSE, Union(mi=MOUSEINPUT(0, 0, 0, flag, 0, 0))) for flag in click_flags(right)]
    batch = (INPUT * len(events))(*events)
    return ctypes.windll.user32.SendInput(len(events), batch, ctypes.sizeof(INPUT)) == len(events)
