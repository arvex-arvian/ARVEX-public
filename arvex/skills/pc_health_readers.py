"""Where the PC health skill's numbers come from, and the limits they are judged by.

Moved out of `pc_health.py` (#1750), which re-exports every name. Read-only through `psutil`: no shell, no
subprocess, no network.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import Protocol

READ_TIMEOUT = 10.0
BATTERY_LOW, BATTERY_OK = 20.0, 25.0  # percent: alert below the first, clear at the second
DISK_LOW, DISK_OK = 10.0, 12.0  # percent free
LOAD_HIGH, LOAD_OK = 90.0, 80.0  # percent used


@dataclass
class Battery:
    percent: float
    charging: bool


@dataclass
class Disk:
    letter: str  # "C", never a path
    free_percent: float
    free_bytes: int


class HealthReader(Protocol):
    """Where the numbers come from. Each method may raise; a test swaps in a fake."""

    def battery(self) -> Battery | None:
        """None on a PC with no battery."""
        ...

    def disks(self) -> list[Disk]: ...

    def cpu(self) -> float: ...

    def memory(self) -> float: ...


class PsutilReader:
    """Reads the real PC. Drives are only listed on Windows, where "fixed" tells local drives from the rest."""

    def battery(self) -> Battery | None:
        import psutil

        found = psutil.sensors_battery()
        if found is None:
            return None
        return Battery(float(found.percent), bool(found.power_plugged))

    def disks(self) -> list[Disk]:
        if sys.platform != "win32":
            return []
        import psutil

        drives: list[Disk] = []
        for part in psutil.disk_partitions(all=False):
            if "fixed" not in part.opts.lower():
                continue
            try:
                usage = psutil.disk_usage(part.mountpoint)
            except OSError:  # one unreadable drive never hides the others
                continue
            drives.append(Disk(part.device[:1].upper(), 100.0 - float(usage.percent), int(usage.free)))
        return drives

    def cpu(self) -> float:
        import psutil

        return float(psutil.cpu_percent(interval=0.3))

    def memory(self) -> float:
        import psutil

        return float(psutil.virtual_memory().percent)


def _system_letter() -> str:
    return (os.environ.get("SystemDrive") or "C:")[:1].upper()
