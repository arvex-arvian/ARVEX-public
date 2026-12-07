"""ARVEX's windows stay on top for the room show (#1976 test by Dilshan: other windows came over them)."""

import logging
import sys

import pytest

from arvex import window_front


def test_only_arvex_windows_count():
    assert window_front._is_arvex("ARVEX") and window_front._is_arvex("ARVEX screen 3")
    assert not window_front._is_arvex("ARVEX bug watch - Google Chrome") and not window_front._is_arvex("Notepad")


def test_no_windows_means_nothing_to_do(monkeypatch):
    monkeypatch.setattr(window_front, "arvex_windows", lambda: [])
    assert window_front.bring_to_front(True) == 0


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_a_real_window_is_really_pinned_and_unpinned(monkeypatch):
    # The log said "pinned" while Windows refused every call, so ask Windows itself.
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                       *[ctypes.c_int] * 4, wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE,
                                       wintypes.LPVOID]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    # Hidden WS_POPUP windows. Seen on Windows 11: a process's first window ignores topmost, so the second is used.
    first, hwnd = (user32.CreateWindowExW(0, "STATIC", "pin test", 0x80000000, 0, 0, 50, 50, None, None, None, None)
                   for _ in range(2))
    assert hwnd

    def on_top() -> bool:
        return bool(user32.GetWindowLongW(hwnd, -20) & 0x8)  # GWL_EXSTYLE, WS_EX_TOPMOST

    monkeypatch.setattr(window_front, "arvex_windows", lambda: [hwnd])
    monkeypatch.setattr(window_front, "_FLAGS", 0x0001 | 0x0002 | 0x0010)  # no SHOWWINDOW: the test shows nothing
    try:
        assert not on_top()
        assert window_front.bring_to_front(True) == 1 and on_top()
        assert window_front.bring_to_front(False) == 1 and not on_top()
    finally:
        for window in (first, hwnd):
            user32.DestroyWindow(wintypes.HWND(window))


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_a_refused_call_is_never_counted_as_pinned(monkeypatch, caplog):
    monkeypatch.setattr(window_front, "arvex_windows", lambda: [0x7FFFFFF1])  # no such window
    with caplog.at_level(logging.INFO, logger="arvex"):
        assert window_front.bring_to_front(True) == 0
    assert "pinned on top" not in caplog.text and "Couldn't pin" in caplog.text
