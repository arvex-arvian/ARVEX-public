"""The battery reading for battery_guard.py (#1655): `GetSystemPowerStatus` through ctypes, no subprocess.

Split out of battery_guard.py (#1779). Copy it next to battery_guard.py wherever that runs, PRIVATE too.
"""
from __future__ import annotations

import ctypes
from dataclasses import dataclass


@dataclass(frozen=True)
class Power:
    on_ac: bool
    percent: int


class _Status(ctypes.Structure):
    _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]


def parse(ac_line: int, flag: int, percent: int) -> Power | None:
    """SYSTEM_POWER_STATUS fields as a Power, or None for no battery (flag 128) or any unknown value (255)."""
    if flag in (128, 255) or ac_line not in (0, 1) or percent > 100:
        return None
    return Power(on_ac=ac_line == 1, percent=percent)


def read() -> Power | None:
    try:
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]  # Windows only
    except AttributeError:
        return None
    status = _Status()
    if not kernel32.GetSystemPowerStatus(ctypes.byref(status)):
        return None
    return parse(status.ACLineStatus, status.BatteryFlag, status.BatteryLifePercent)
