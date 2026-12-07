"""The PC's monitors, numbered the way Windows Settings numbers them (1 to 4 on Dilshan's PC).

Where the screens are lives in `monitors_places.py` and their nicknames in `monitors_names.py` (#1731); every
name is imported back here.
"""

from __future__ import annotations

import logging
import re
import sys
from dataclasses import dataclass, replace

from .monitors_names import (  # noqa: F401
    _NAME_FILLER,
    _SCREEN_WORD,
    NO_SCREENS,
    SCREENS_SEEN,
    nickname_numbers,
    nicknames,
    parse_names,
    plain_name,
    screen_by_name,
    screen_label,
    which_screens,
)
from .monitors_places import (  # noqa: F401
    DIRECTIONS,
    describe,
    directions,
    missing_screen,
    screen_by_number,
    screen_toward,
)

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Monitor:
    number: int  # the number Windows shows in Settings > Display
    x: int  # physical pixels, top-left of the virtual desktop is not always 0, 0
    y: int
    width: int
    height: int
    scale: float = 1.0  # 1.5 for 150% scaling
    primary: bool = False

    @property
    def portrait(self) -> bool:
        return self.height > self.width


def display_number(device: str) -> int | None:
    """3 for "\\\\.\\DISPLAY3", the name Windows gives each monitor."""
    match = re.search(r"DISPLAY(\d+)$", device)
    return int(match.group(1)) if match else None


def next_free_number(found: list[Monitor]) -> int:
    used = {m.number for m in found}
    return next(n for n in range(1, len(used) + 2) if n not in used)


def list_monitors() -> list[Monitor]:
    """Every monitor, sorted by number. Empty when they can't be read (not Windows, or an error)."""
    if sys.platform != "win32":
        return []
    try:
        return _windows_monitors()
    except Exception as exc:  # a broken Windows call must not stop ARVEX starting
        log.warning("Couldn't read the monitor layout (%s); using one screen.", exc)
        return []


def _windows_monitors() -> list[Monitor]:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    try:
        # Per-monitor v2, for real pixel positions. This applies to the whole ARVEX process, which
        # has no windows of its own, so nothing else changes.
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except (AttributeError, OSError):
        pass

    class MonitorInfoEx(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]

    def dpi(handle) -> int:
        try:
            x, y = wintypes.UINT(), wintypes.UINT()
            if ctypes.windll.shcore.GetDpiForMonitor(handle, 0, ctypes.byref(x), ctypes.byref(y)) == 0:
                return x.value or 96
        except (AttributeError, OSError):
            pass
        return 96

    found: list[Monitor] = []

    def visit(handle, _hdc, _rect, _data):
        info = MonitorInfoEx()
        info.cbSize = ctypes.sizeof(MonitorInfoEx)
        if user32.GetMonitorInfoW(handle, ctypes.byref(info)):
            r = info.rcMonitor
            number = display_number(info.szDevice)
            if number is None or any(m.number == number for m in found):
                number = next_free_number(found)
            found.append(Monitor(number, r.left, r.top, r.right - r.left, r.bottom - r.top,
                                 scale=dpi(handle) / 96, primary=bool(info.dwFlags & 1)))
        return True

    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                                  ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)(visit)
    user32.EnumDisplayMonitors(None, None, callback, 0)
    return sorted(found, key=lambda m: m.number)


def renumber(monitors: list[Monitor], order: list[int]) -> list[Monitor]:
    """Give the monitors the numbers Windows Settings shows, which can differ from the DISPLAYn names.

    `order` lists the DISPLAYn numbers in Settings order: [1, 3, 4, 2] means Settings' screen 2
    is DISPLAY3. Monitors it leaves out keep their number if it is free, else get the next free one.
    An `order` naming a screen that isn't plugged in (say one was unplugged) was written for another
    desk, so it is ignored rather than scrambling the numbers. Called once per run, so this logs once.
    """
    by_display = {m.number: m for m in monitors}
    if any(display not in by_display for display in order):
        log.info("ARVEX_SCREEN_NUMBERS (%s) names a screen that isn't plugged in now, so it is ignored.",
                 ",".join(map(str, order)))
        order = []
    result: list[Monitor] = []
    for settings_number, display in enumerate(order, start=1):
        if display in by_display:
            result.append(replace(by_display.pop(display), number=settings_number))
    for m in by_display.values():
        number = m.number if all(r.number != m.number for r in result) else next_free_number(result)
        result.append(replace(m, number=number))
    return sorted(result, key=lambda m: m.number)


def main_display(monitors: list[Monitor], fallback: Monitor) -> Monitor:
    """The main display, whose scaling Chrome and Edge use for --window-position; `fallback` if none is marked."""
    return next((m for m in monitors if m.primary), fallback)


def window_spot(monitor: Monitor, monitors: list[Monitor], size: tuple[int, int] = (640, 480)) -> tuple[int, int]:
    """Where to put a small browser window so it lands in the middle of `monitor`.

    Edge and Chrome read --window-position in their own scaled units, which match the
    physical pixels divided by the main display's scaling; aiming at the middle of the
    screen keeps the window on it even when screens use different scaling.
    """
    main = main_display(monitors, monitor)
    centre_x = monitor.x / main.scale + monitor.width / monitor.scale / 2
    centre_y = monitor.y / main.scale + monitor.height / monitor.scale / 2
    return round(centre_x - size[0] / 2), round(centre_y - size[1] / 2)


def window_box(monitor: Monitor, monitors: list[Monitor]) -> tuple[int, int, int, int]:
    """(x, y, width, height) for a browser window that fills `monitor`.

    Position is in the main display's scaled units, like `window_spot`; size is in the monitor's own
    scaled units, which is what Chrome's --window-size means once the window is on that monitor.
    """
    main = main_display(monitors, monitor)
    return (round(monitor.x / main.scale), round(monitor.y / main.scale),
            round(monitor.width / monitor.scale), round(monitor.height / monitor.scale))
