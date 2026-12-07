"""The real Windows keyboard adapter and `make_adapter()`. Split from keyboard.py (#1748)."""

from __future__ import annotations

import contextlib
import sys

from ._keyboard_text import MODS
from ._keyboard_types import Combo, Focus, FocusChanged, FocusUnknown, InputBlocked, KeyboardAdapter, UnavailableAdapter


def make_adapter() -> KeyboardAdapter:
    if sys.platform != "win32":
        return UnavailableAdapter("not Windows")
    try:
        import comtypes  # noqa: F401
    except ImportError:
        return UnavailableAdapter("comtypes is not installed")
    return WindowsKeyboardAdapter()


class WindowsKeyboardAdapter:  # pragma: no cover  (Windows only; needs a real desktop)
    """The real thing. Windows-only imports happen inside the methods, so Linux can import this file."""

    _VK = {"enter": 0x0D, "tab": 0x09, "esc": 0x1B, "backspace": 0x08, "delete": 0x2E, "left": 0x25, "up": 0x26,
           "right": 0x27, "down": 0x28, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22}
    _EXTENDED = frozenset({"delete", "left", "up", "right", "down", "home", "end", "pageup", "pagedown"})
    _MOD_VK = {"ctrl": 0x11, "shift": 0x10, "alt": 0x12}

    @staticmethod
    @contextlib.contextmanager
    def _com():
        import comtypes

        comtypes.CoInitialize()
        try:
            yield
        finally:
            comtypes.CoUninitialize()

    @staticmethod
    def _foreground() -> int:
        import ctypes

        return int(ctypes.windll.user32.GetForegroundWindow() or 0)

    def focus(self) -> Focus:
        from ..apps import foreground_exe

        hwnd = self._foreground()
        if not hwnd:  # locked PC, secure desktop, UAC prompt
            raise FocusUnknown("no foreground window")
        try:
            with self._com():
                from comtypes.client import CreateObject, GetModule

                GetModule("UIAutomationCore.dll")
                from comtypes.gen import UIAutomationClient as uia

                automation = CreateObject("{ff48dba4-60ef-4201-aa87-54103eef594e}", interface=uia.IUIAutomation)
                element = automation.GetFocusedElement()
                return Focus(hwnd, bool(element.CurrentIsPassword), foreground_exe(hwnd))
        except Exception as e:  # COMError, a changed comtypes API: fail closed
            raise FocusUnknown("focus check failed") from e

    def modifiers_held(self) -> bool:
        import ctypes

        return any(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000 for vk in (0x11, 0x12, 0x5B, 0x5C))

    def _send(self, events: list[tuple[int, int, int]], hwnd: int) -> None:
        from ..winput import send_keys

        if self._foreground() != hwnd:
            raise FocusChanged()
        if not send_keys(events):
            raise InputBlocked()

    def type_text(self, text: str, hwnd: int) -> None:
        from ..winput import KEYEVENTF_KEYUP, KEYEVENTF_UNICODE

        units = [int.from_bytes(text.encode("utf-16-le")[i:i + 2], "little")
                 for i in range(0, len(text.encode("utf-16-le")), 2)]
        events = []
        for unit in units:  # a character outside the BMP is two units, sent one after the other
            events.append((0, unit, KEYEVENTF_UNICODE))
            events.append((0, unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
        self._send(events, hwnd)

    def press(self, combo: Combo, hwnd: int) -> None:
        from ..winput import KEYEVENTF_KEYUP

        key = combo.key
        if key in self._VK:
            vk = self._VK[key]
        elif key[0] == "f" and len(key) > 1:
            vk = 0x70 + int(key[1:]) - 1
        else:
            vk = ord(key.upper())
        extended = 0x0001 if key in self._EXTENDED else 0
        mods = [self._MOD_VK[m] for m in MODS if m in combo.mods]
        events = ([(m, 0, 0) for m in mods] + [(vk, 0, extended), (vk, 0, extended | KEYEVENTF_KEYUP)]
                  + [(m, 0, KEYEVENTF_KEYUP) for m in reversed(mods)])  # every key goes up again
        self._send(events, hwnd)
