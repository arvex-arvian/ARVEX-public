# Air cursor Win32 window: a click-through layered window on its own thread that sits on the real cursor.
# Part of arvex/aircursor.py (#1728).

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

from .aircursor_look import AIR_CURSOR, DEFAULT_SCALE, TICK_MS, AirState, Frame, Look, LookTracker
from .aircursor_sprite import nearest_scale, sprite_bytes
from .aircursor_winapi import load_win32

log = logging.getLogger("arvex.aircursor")


class _Win32Overlay:  # pragma: no cover - needs Windows; checked by hand (see the PR)
    """A 96x96 per-pixel-alpha layered window that sits on the real cursor, drawn with ctypes."""

    WM_CLOSE, WM_DESTROY, WM_TIMER, WM_APP = 0x0010, 0x0002, 0x0113, 0x8000
    WS_POPUP = 0x80000000
    # LAYERED | TRANSPARENT (click-through) | TOOLWINDOW (no taskbar, no Alt+Tab) | NOACTIVATE | TOPMOST
    WS_EX = 0x00080000 | 0x00000020 | 0x00000080 | 0x08000000 | 0x00000008
    SWP_NOSIZE, SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x0001, 0x0010, 0x0040
    SW_HIDE = 0
    ULW_ALPHA = 0x00000002
    WDA_EXCLUDEFROMCAPTURE = 0x00000011  # keeps the dot out of ARVEX's own screen reads and recordings
    SPI_GETCLIENTAREAANIMATION = 0x1042
    PER_MONITOR_AWARE_V2 = -4
    MONITOR_DEFAULTTONEAREST = 2
    MDT_EFFECTIVE_DPI = 0

    def __init__(self) -> None:
        self._hwnd = None
        self._thread_id = 0
        self._closed = threading.Event()

    def wake(self) -> None:
        if self._hwnd:
            import ctypes
            ctypes.windll.user32.PostMessageW(self._hwnd, self.WM_APP, 0, 0)

    def close(self) -> None:
        self._closed.set()
        if self._hwnd:
            import ctypes
            ctypes.windll.user32.PostMessageW(self._hwnd, self.WM_CLOSE, 0, 0)

    def run(self, get_state: Callable[[], AirState | None], ready: threading.Event) -> bool:
        import ctypes
        from ctypes import wintypes

        user32, gdi32, kernel32, shcore, POINT, SIZE, BLEND, BMIH, WNDPROC, WNDCLASS = load_win32(
            self.PER_MONITOR_AWARE_V2)

        def proc(hwnd, msg, wparam, lparam):  # never raises: an exception in a wndproc can crash the process
            try:
                if msg == self.WM_CLOSE:
                    user32.DestroyWindow(hwnd)
                    return 0
                if msg == self.WM_DESTROY:
                    user32.KillTimer(hwnd, 1)
                    user32.PostQuitMessage(0)
                    return 0
                if msg in (self.WM_TIMER, self.WM_APP):
                    tick()
                    return 0
            except Exception as exc:  # noqa: BLE001
                log.debug("Air cursor tick failed: %s", type(exc).__name__)
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        wndproc = WNDPROC(proc)  # kept alive for the whole run: a collected callback crashes
        cls = WNDCLASS()
        cls.proc, cls.name = wndproc, "ArvexAirCursor"
        cls.inst = kernel32.GetModuleHandleW(None)
        if not user32.RegisterClassW(ctypes.byref(cls)) and ctypes.get_last_error() != 1410:  # 1410: exists
            return False
        hwnd = user32.CreateWindowExW(self.WS_EX, cls.name, "ARVEX air cursor", self.WS_POPUP, 0, 0, 1, 1, None,
                                      None, cls.inst, None)
        if not hwnd:
            return False
        self._hwnd = hwnd
        dibs: dict[int, tuple[int, ctypes.c_void_p]] = {}  # size -> (bitmap, pixel pointer)
        dcs: list = [None, None]  # screen DC, memory DC

        def cleanup() -> None:
            self._hwnd = None
            if user32.IsWindow(hwnd):
                user32.DestroyWindow(hwnd)
            for bmp, _bits in dibs.values():
                gdi32.DeleteObject(bmp)
            if dcs[1]:
                gdi32.DeleteDC(dcs[1])
            if dcs[0]:
                user32.ReleaseDC(None, dcs[0])
            user32.UnregisterClassW(cls.name, cls.inst)

        try:
            if self._closed.is_set():  # close() came in before the window existed: don't start a loop
                cleanup()
                return False
            user32.SetWindowDisplayAffinity(hwnd, self.WDA_EXCLUDEFROMCAPTURE)  # best effort, older Windows ignores
            dcs[0] = user32.GetDC(None)
            dcs[1] = gdi32.CreateCompatibleDC(dcs[0])
        except BaseException:
            cleanup()
            raise
        screen_dc, mem_dc = dcs
        tracker = LookTracker()
        cache: dict[tuple[Frame, float], bytes] = {}
        shown = {"frame": None, "scale": 0.0, "pos": None, "visible": False, "reduced": False, "checked": 0.0}

        def dib(size: int):
            if size not in dibs:
                info = BMIH(ctypes.sizeof(BMIH), size, -size, 1, 32, 0, 0, 0, 0, 0, 0)
                bits = ctypes.c_void_p()
                bmp = gdi32.CreateDIBSection(mem_dc, ctypes.byref(info), 0, ctypes.byref(bits), None, 0)
                dibs[size] = (bmp, bits)
            return dibs[size]

        def reduced_motion(now: float) -> bool:
            if now - shown["checked"] > 1.0:  # Windows "Show animations" off
                shown["checked"] = now
                flag = wintypes.BOOL(1)
                if user32.SystemParametersInfoW(self.SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(flag), 0):
                    shown["reduced"] = not flag.value
            return bool(shown["reduced"])

        def tick() -> None:
            state = get_state()
            if self._closed.is_set():
                return
            now = time.monotonic()
            frame = tracker.frame(state, now, reduced_motion(now))
            if frame.look is Look.HIDDEN:
                if shown["visible"]:
                    user32.ShowWindow(hwnd, self.SW_HIDE)
                    shown["visible"] = False
                shown["frame"] = None
                return
            pt = POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            scale = DEFAULT_SCALE
            dpi_x, dpi_y = wintypes.UINT(96), wintypes.UINT(96)
            mon = user32.MonitorFromPoint(pt, self.MONITOR_DEFAULTTONEAREST)
            if mon and shcore.GetDpiForMonitor(mon, self.MDT_EFFECTIVE_DPI, ctypes.byref(dpi_x),
                                               ctypes.byref(dpi_y)) == 0:
                scale = nearest_scale(dpi_x.value)
            size = round(AIR_CURSOR["sprite_px"] * scale)
            if frame != shown["frame"] or scale != shown["scale"]:
                key = (frame, scale)
                if key not in cache:
                    if len(cache) > 400:
                        cache.clear()
                    cache[key] = sprite_bytes(frame, scale)
                _bmp, bits = dib(size)
                ctypes.memmove(bits, cache[key], len(cache[key]))
                old = gdi32.SelectObject(mem_dc, _bmp)
                dst_size, src, blend = SIZE(size, size), POINT(0, 0), BLEND(0, 0, 255, 1)  # AC_SRC_ALPHA
                user32.UpdateLayeredWindow(hwnd, screen_dc, None, ctypes.byref(dst_size), mem_dc,
                                           ctypes.byref(src), 0, ctypes.byref(blend), self.ULW_ALPHA)
                gdi32.SelectObject(mem_dc, old)
                shown["frame"], shown["scale"] = frame, scale
            pos = (pt.x - size // 2, pt.y - size // 2)
            if pos != shown["pos"] or not shown["visible"]:
                user32.SetWindowPos(hwnd, wintypes.HWND(-1), pos[0], pos[1], 0, 0,
                                    self.SWP_NOSIZE | self.SWP_NOACTIVATE | self.SWP_SHOWWINDOW)
                shown["pos"], shown["visible"] = pos, True

        msg = wintypes.MSG()
        try:
            if not user32.SetTimer(hwnd, 1, TICK_MS, None):
                return False
            ready.set()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            cleanup()
        return True
