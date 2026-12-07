"""The one Task Scheduler task scripts/rc_keepwarm.py looks after (#1121, #1835): is "ARVEX RC session" running, start
it, end it, and wait for either. Moved out of rc_keepwarm.py (#1570, file size guard #1641); it re-exports these names.
Only that fixed task name is ever passed to schtasks, as list arguments, with no shell.
"""

from __future__ import annotations

import csv
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone

from arvex.watch.rc_warm import SESSION_TASK

QUERY_TIMEOUT = 10.0  # one schtasks call
COME_UP_WITHIN = 20.0  # after a start, how long to wait for the task to show Running
END_WITHIN = 10.0  # after /End, how long to wait for the task to stop showing Running
POLL_EVERY = 2.0
RUNNING = "Running"  # schtasks' status word on an English Windows

Schtasks = Callable[[list[str]], "tuple[int, str] | None"]  # args after "schtasks" -> (exit code, stdout) or None


def run_schtasks(args: list[str]) -> tuple[int, str] | None:
    """`schtasks <args>` with a timeout, list arguments, no shell, no window. None: not Windows, or it hung."""
    try:
        done = subprocess.run(["schtasks", *args], capture_output=True, text=True, timeout=QUERY_TIMEOUT,
                              stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.returncode, done.stdout


def is_running(schtasks: Schtasks) -> bool:
    """Whether the session task is running now. A failed query counts as not running (see rc_warm.decide)."""
    answer = schtasks(["/Query", "/TN", SESSION_TASK, "/FO", "CSV", "/NH"])
    if answer is None or answer[0] != 0:
        return False
    return any(len(row) >= 3 and row[2].strip() == RUNNING for row in csv.reader(answer[1].splitlines()))


def start_session(schtasks: Schtasks) -> bool:
    answer = schtasks(["/Run", "/TN", SESSION_TASK])
    return answer is not None and answer[0] == 0


def end_session(schtasks: Schtasks) -> bool:
    """`schtasks /End` on the session task only (#1835): the idle refresh."""
    answer = schtasks(["/End", "/TN", SESSION_TASK])
    return answer is not None and answer[0] == 0


@dataclass
class Clock:
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)
    mono: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep


def _wait_for(schtasks: Schtasks, clock: Clock, running: bool, within: float) -> float | None:
    start = clock.mono()
    while True:
        if is_running(schtasks) == running:
            return clock.mono() - start
        if clock.mono() - start >= within:
            return None
        clock.sleep(POLL_EVERY)


def wait_running(schtasks: Schtasks, clock: Clock) -> float | None:
    """Seconds from now until the session task shows Running, or None if it didn't within COME_UP_WITHIN."""
    return _wait_for(schtasks, clock, True, COME_UP_WITHIN)


def wait_ended(schtasks: Schtasks, clock: Clock) -> bool:
    """Whether the session task stopped showing Running within END_WITHIN, so `/Run` isn't skipped as a second copy."""
    return _wait_for(schtasks, clock, False, END_WITHIN) is not None
