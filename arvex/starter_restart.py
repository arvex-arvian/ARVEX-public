"""The phone starter restarts itself when the code on disk changes (#1968).

On 23 Nov the starter had run old code for days: updating ARVEX doesn't restart it, because it runs on its own
from a Startup shortcut, and the phone's Start press matched no route of the old code. So about once a minute it
compares the commit it started with (arvex/codeversion.py) with the one on disk. When they differ it hands its
port to a new starter (arvex/starter_serve.py), but never while a launch it started is in progress or the
updater is still installing. A version whose new starter didn't come up is tried again only after half an hour.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

from .codeversion import disk_version
from .config import PROJECT_ROOT

log = logging.getLogger("arvex.starter")

CHECK_EVERY = 60.0
RETRY_AFTER = 30 * 60.0  # seconds before a version whose new starter didn't come up is tried again
LAUNCH_GAP = 120.0  # seconds after a launch that count as "in progress" (ARVEX loading); START_GAP in starter_app
STAY, WAIT, RESTART = "stay", "wait", "restart"

_last_launch: float | None = None  # when launch_arvex last ran, for the phone's start and the lifeguard's alike


def note_launch(clock: Callable[[], float] = time.monotonic) -> None:
    global _last_launch
    _last_launch = clock()


def launched_recently(clock: Callable[[], float] = time.monotonic) -> bool:
    return _last_launch is not None and clock() - _last_launch < LAUNCH_GAP


def decide(started_with: str | None, on_disk: str | None, busy: bool, updating: bool) -> str:
    """STAY when the code is the same or either version can't be told; WAIT while busy or updating; else RESTART."""
    if started_with is None or on_disk is None or started_with == on_disk:
        return STAY
    if busy or updating:
        return WAIT
    return RESTART


def updater_running() -> bool:
    """Whether `python -m arvex.updater` runs: git may be done while pip is still installing. Read-only."""
    try:
        import psutil  # lazy: tests pass a fake check instead
    except ImportError:
        return False
    try:
        for proc in psutil.process_iter(["cmdline"]):
            cmdline = proc.info.get("cmdline") or []
            if any(a == "-m" and b == "arvex.updater" for a, b in zip(cmdline, cmdline[1:], strict=False)):
                return True
    except (psutil.Error, OSError) as exc:
        log.debug("Couldn't list processes (%s)", type(exc).__name__)
    return False


async def stop_task(task: asyncio.Task[None], timeout: float) -> None:
    """Cancel `task` and wait at most `timeout` s: before 3.12 wait_for (in port_open) can lose the cancel, and a
    handover must still end. A task that is still running or had failed shows up in starter.log."""
    task.cancel()
    await asyncio.wait({task}, timeout=timeout)
    if not task.done():
        log.warning("The %s task didn't stop within %g s; closing without it", task.get_name(), timeout)
    elif not task.cancelled() and (exc := task.exception()) is not None:
        log.error("The %s task had stopped with an error (%s)", task.get_name(), type(exc).__name__)


def successor_command(root: Path = PROJECT_ROOT, pid: int | None = None) -> list[str]:
    """The new starter: the same pythonw as the Startup shortcut (scripts/install-starter.bat), so a stray
    system-Python starter is replaced by the venv one. Fixed: nothing from a request goes into it."""
    venv = root / ".venv" / "Scripts" / "pythonw.exe"
    python = str(venv) if venv.is_file() else sys.executable
    return [python, "-m", "arvex.starter", "--after", str(os.getpid() if pid is None else pid)]


def after_pid(argv: list[str]) -> int | None:
    """`--after PID`: the starter this one takes over from, for the log."""
    parser = argparse.ArgumentParser(prog="arvex.starter", description="The ARVEX phone starter.")
    parser.add_argument("--after", type=int, default=None, help="the starter process this one replaces")
    return parser.parse_args(argv).after


async def watch(started_with: str | None, handover: Callable[[str | None, str], Awaitable[bool]],
                busy: Callable[[], bool], *, read: Callable[[], str | None] = disk_version,
                updating: Callable[[], bool] = updater_running, every: float = CHECK_EVERY,
                sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                clock: Callable[[], float] = time.monotonic) -> None:
    """Check the code on disk every `every` seconds. Returns once `handover` says a new starter took the port.
    A version whose new starter didn't come up waits RETRY_AFTER (a hand `git pull` may still need its `pip
    install`). One failed check never stops it."""
    tried: dict[str, float] = {}  # versions whose new starter didn't come up, and when
    told: set[str] = set()  # versions already logged as waiting
    while True:
        await sleep(every)
        try:
            on_disk = await asyncio.to_thread(read)
            if on_disk in tried and clock() - tried[on_disk] < RETRY_AFTER:
                continue
            if decide(started_with, on_disk, False, False) == STAY:
                continue  # the same code: no process scan for the updater
            update_running = await asyncio.to_thread(updating)
            # busy() last, with no await before decide: a phone Start during the scan above still counts
            action = decide(started_with, on_disk, busy(), update_running)
            if action == WAIT and on_disk not in told:
                told.add(on_disk)
                log.info("starter code changed (%s → %s); restarting once the launch or update is done",
                         started_with, on_disk)
            elif action == RESTART:
                if await handover(started_with, on_disk):
                    return
                tried = {on_disk: clock()}  # only the latest version: the dict never grows
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the starter keeps serving whatever one check does
            log.warning("The starter's code check failed (%s)", type(exc).__name__)
