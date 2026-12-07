"""What the MWB watchdog (#1942) does to the PC: tasklist, start, taskkill, port probe, and the ntfy push.

Split from scripts/mwb_watchdog.py so the decision logic there stays small and testable with fakes.
"""

from __future__ import annotations

import asyncio
import socket
import subprocess
from collections.abc import Callable
from dataclasses import dataclass

PROCESS = "MouseWithoutBorders.exe"
MWB_PORT = 15101  # MWB's message port
CONNECT_TIMEOUT = 2.0
NTFY_TIMEOUT = 5.0


@dataclass
class Ops:
    """What the watchdog does to the PC. The tests swap in fakes."""
    running: Callable[[], bool]
    start: Callable[[], bool]
    stop: Callable[[], None]
    reachable: Callable[[str], bool]  # address -> does MWB's port answer


def _tasklist_has(name: str) -> bool:
    out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {name}", "/FO", "CSV", "/NH"],
                         capture_output=True, text=True, timeout=15, check=False).stdout
    return name.lower() in out.lower()


# MWB must outlive this run: not in the task's job object, no window, no shared console
DETACH_FLAGS = sum(getattr(subprocess, n, 0) for n in
                   ("CREATE_NO_WINDOW", "DETACHED_PROCESS", "CREATE_NEW_PROCESS_GROUP", "CREATE_BREAKAWAY_FROM_JOB"))
# a job that forbids breakaway makes CreateProcess fail with access denied: retry without that flag
NO_BREAKAWAY_FLAGS = DETACH_FLAGS & ~getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0)


def windows_ops(exe: str) -> Ops:
    def start() -> bool:
        for flags in dict.fromkeys((DETACH_FLAGS, NO_BREAKAWAY_FLAGS)):
            try:
                subprocess.Popen([exe], creationflags=flags, close_fds=True)  # noqa: S603
                return True
            except OSError:
                continue
        return False

    def stop() -> None:
        subprocess.run(["taskkill", "/IM", PROCESS, "/F"], capture_output=True, timeout=15, check=False)

    def reachable(addr: str) -> bool:
        try:
            with socket.create_connection((addr, MWB_PORT), timeout=CONNECT_TIMEOUT):
                return True
        except OSError:
            return False

    return Ops(lambda: _tasklist_has(PROCESS), start, stop, reachable)


def ntfy_push(text: str) -> bool:
    from arvex.notify import Urgency
    from scripts.office_alarm_push import _ntfy  # imported late: only a restart storm needs aiohttp
    channel = _ntfy()
    if channel is None or not channel.configured:
        return False
    try:
        return bool(asyncio.run(asyncio.wait_for(channel.send(text, Urgency.NORMAL), NTFY_TIMEOUT)))
    except Exception:  # noqa: BLE001  a failed push must not stop the watchdog
        return False
