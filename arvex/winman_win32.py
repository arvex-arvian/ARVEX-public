"""`RealWindowManager`: the Win32 calls behind `arvex.winman` (moved out of winman.py, #1733).

`ctypes` is imported lazily, so this module imports on any OS. Import it from `arvex.winman`, which re-exports it.
Window titles are only used to match and to leave ARVEX's own windows out: they are never logged, spoken or sent
to Claude.
"""

from __future__ import annotations

from .launcher import is_own_window
from .winman_shapes import Rect, Window, frame_adjust


class RealWindowManager:  # pragma: no cover  (Windows only; needs a real desktop)
    available = True

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        self._c, self._w = ctypes, wintypes
        self._user32 = ctypes.windll.user32
        self._dwm = ctypes.windll.dwmapi

    def _frame(self, hwnd) -> Rect:
        rect = self._w.RECT()
        if self._dwm.DwmGetWindowAttribute(hwnd, 9, self._c.byref(rect), self._c.sizeof(rect)) != 0:  # EXTENDED_FRAME
            self._user32.GetWindowRect(hwnd, self._c.byref(rect))
        return Rect(rect.left, rect.top, rect.right, rect.bottom)

    def _window_rect(self, hwnd) -> Rect:
        rect = self._w.RECT()
        self._user32.GetWindowRect(hwnd, self._c.byref(rect))
        return Rect(rect.left, rect.top, rect.right, rect.bottom)

    def _work_area(self, hwnd) -> Rect:
        try:
            return self._monitor_work(self._user32.MonitorFromWindow(hwnd, 2))  # MONITOR_DEFAULTTONEAREST
        except OSError:
            return Rect(0, 0, 0, 0)

    def work_area_at(self, x: int, y: int) -> Rect:
        self._user32.MonitorFromPoint.argtypes = [self._w.POINT, self._w.DWORD]
        self._user32.MonitorFromPoint.restype = self._w.HMONITOR
        return self._monitor_work(self._user32.MonitorFromPoint(self._w.POINT(x, y), 2))

    def _monitor_work(self, monitor) -> Rect:
        class MONITORINFO(self._c.Structure):
            _fields_ = [("cbSize", self._w.DWORD), ("rcMonitor", self._w.RECT), ("rcWork", self._w.RECT),
                        ("dwFlags", self._w.DWORD)]

        info = MONITORINFO()
        info.cbSize = self._c.sizeof(MONITORINFO)
        if not self._user32.GetMonitorInfoW(monitor, self._c.byref(info)):
            raise OSError("no such monitor")
        w = info.rcWork
        return Rect(w.left, w.top, w.right, w.bottom)

    def _title(self, hwnd) -> str:
        n = self._user32.GetWindowTextLengthW(hwnd)
        buf = self._c.create_unicode_buffer(n + 1)
        self._user32.GetWindowTextW(hwnd, buf, n + 1)
        return buf.value

    def _cloaked(self, hwnd) -> bool:
        value = self._w.DWORD()
        return self._dwm.DwmGetWindowAttribute(hwnd, 14, self._c.byref(value), 4) == 0 and bool(value.value)

    def _alt_tab(self, hwnd) -> bool:
        u = self._user32
        if not u.IsWindowVisible(hwnd) or u.GetWindow(hwnd, 4) != 0:  # GW_OWNER
            return False
        if u.GetWindowLongW(hwnd, -20) & 0x80:  # WS_EX_TOOLWINDOW
            return False
        return bool(u.GetWindowTextLengthW(hwnd)) and not self._cloaked(hwnd)

    def _window(self, hwnd, exes: dict) -> Window:
        from .apps import foreground_exe

        pid = self._w.DWORD()
        self._user32.GetWindowThreadProcessId(hwnd, self._c.byref(pid))
        if pid.value not in exes:
            exes[pid.value] = foreground_exe(hwnd)
        exe, title = exes[pid.value], self._title(hwnd)
        return Window(int(hwnd), exe, title, bool(self._user32.IsIconic(hwnd)), bool(self._user32.IsZoomed(hwnd)),
                      self._frame(hwnd), self._work_area(hwnd), is_own_window(exe, title))

    def windows(self) -> list[Window]:
        found: list[int] = []
        proc = self._c.WINFUNCTYPE(self._w.BOOL, self._w.HWND, self._w.LPARAM)

        def visit(hwnd, _):
            if self._alt_tab(hwnd):
                found.append(hwnd)
            return True

        self._user32.EnumWindows(proc(visit), 0)  # z-order, front first
        exes: dict = {}
        return [self._window(h, exes) for h in found]

    def front(self) -> Window | None:
        hwnd = self._user32.GetForegroundWindow()
        return self._window(hwnd, {}) if hwnd else None

    def focus(self, handle: int) -> bool:
        if self._user32.IsIconic(handle):
            self._user32.ShowWindow(handle, 9)  # SW_RESTORE
        self._user32.SetForegroundWindow(handle)  # Windows may refuse from the background
        return int(self._user32.GetForegroundWindow() or 0) == handle

    def minimise(self, handle: int) -> None:
        if not self._user32.ShowWindowAsync(handle, 7):  # SW_SHOWMINNOACTIVE: a hung app can't block ARVEX
            raise OSError("minimise refused")

    def restore(self, handle: int) -> None:
        if not self._user32.ShowWindowAsync(handle, 9):  # SW_RESTORE
            raise OSError("restore refused")

    def maximise(self, handle: int) -> None:
        if not self._user32.ShowWindowAsync(handle, 3):  # SW_MAXIMIZE
            raise OSError("maximise refused")

    def place(self, handle: int, rect: Rect) -> None:
        self._user32.ShowWindow(handle, 9)  # out of maximised or minimised first
        want = frame_adjust(rect, self._window_rect(handle), self._frame(handle))
        if not self._user32.SetWindowPos(handle, 0, want.left, want.top, want.width, want.height,
                                         0x0004 | 0x0010):  # SWP_NOZORDER | SWP_NOACTIVATE
            raise OSError("place refused")  # an elevated window, for example

    def exists_minimised(self, handle: int) -> bool:
        return bool(self._user32.IsWindow(handle)) and bool(self._user32.IsIconic(handle))
