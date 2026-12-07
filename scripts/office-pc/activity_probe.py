r"""Activity probe for PRIVATE (#1665): how long since the signed-in user last touched the keyboard or mouse.

The runner and private_pause.py run as SYSTEM in session 0, where `GetLastInputInfo` always looks idle. So this
small script runs as Dilshan, from a scheduled task "at logon, repeat every 1 minute, only when the user is logged
on" (`pythonw activity_probe.py`), and writes one file the controller reads:

    C:\ProgramData\ARVEX-office\activity.json   {"idle_s": 312, "at": <epoch seconds>}

Only those two numbers are stored: no keys, window titles or app names. A locked screen still counts input. It never
starts or stops anything. The file is written whole through state_file.py, so a cut-off write can't half-fill it.
"""
from __future__ import annotations

import ctypes
import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # loaded by file path, not as a package
import state_file  # noqa: E402 - sits next to this file
from private_pause_config import ACTIVITY  # noqa: E402 - sits next to this file


class _LastInput(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint32)]


def idle_seconds(tick_ms: int, last_input_ms: int) -> int:
    """Seconds since the last input. Both are 32-bit millisecond ticks, which wrap every 49.7 days."""
    return ((tick_ms - last_input_ms) & 0xFFFFFFFF) // 1000


def read() -> int | None:
    """Idle seconds of this session, or None off Windows or when the call fails."""
    try:
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32  # type: ignore[attr-defined]  # Windows only
    except AttributeError:
        return None
    info = _LastInput()
    info.cbSize = ctypes.sizeof(_LastInput)
    if not user32.GetLastInputInfo(ctypes.byref(info)):
        return None
    kernel32.GetTickCount.restype = ctypes.c_uint32
    return idle_seconds(kernel32.GetTickCount(), info.dwTime)


def probe(path: pathlib.Path = ACTIVITY, read=read, now=time.time, log=None) -> bool:
    """One reading written to `path`. False, with nothing written, when there is no reading or the write failed: the
    file then goes stale and the controller falls back to 2 jobs at once."""
    idle = read()
    if idle is None:
        return False
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    return state_file.save(path, {"idle_s": int(idle), "at": int(now())}, log)


if __name__ == "__main__":
    sys.exit(0 if probe() else 1)
