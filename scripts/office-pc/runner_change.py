"""One runner's capacity change for light and full mode (#1617), moved out of gentle_runner.py (#1778).

gentle_runner.py re-exports every name here.
"""
from __future__ import annotations

import re
import time

WAIT = 2 * 3600 + 5 * 60  # the runner's own shutdown_timeout (2h) plus a margin
POLL = 15
CAPACITY = re.compile(r"^(\s*capacity:\s*)(\d+)\s*$", re.MULTILINE)


def current_capacity(config: str) -> int | None:
    m = CAPACITY.search(config)
    return int(m.group(2)) if m else None


def with_capacity(config: str, capacity: int) -> str:
    return CAPACITY.sub(lambda m: f"{m.group(1)}{capacity}", config, count=1)


def change_runner(name: str, capacity: int, win, say, sleep=time.sleep, clock=time.monotonic,
                  pending: bool = False, on_drain=None) -> str:
    """One runner. Returns "unchanged", "restarted", "pending" (jobs still running at the limit) or "failed".

    `pending` means an earlier run wrote this capacity but the running process never restarted, so the config alone
    does not prove the runner has it: the restart step runs again. `on_drain(name)` runs just before the Ctrl+C."""
    try:
        config = win.read_config(name)
    except OSError as err:
        say(f"{name}: cannot read its config ({type(err).__name__}); nothing changed.")
        return "failed"
    have = current_capacity(config)
    if have is None:
        say(f"{name}: its config has no 'capacity:' line; nothing changed.")
        return "failed"
    try:
        pid = win.find_pid(name)
    except RuntimeError as err:
        say(f"{name}: {err}; nothing changed.")
        return "failed"
    if have == capacity and pid is not None and not pending:
        say(f"{name}: already at {capacity} job(s) at once; nothing to do.")
        return "unchanged"
    try:
        if have != capacity:
            win.write_config(name, with_capacity(config, capacity))
    except OSError as err:
        say(f"{name}: cannot write its config ({type(err).__name__}); nothing changed.")
        return "failed"
    if pid is None:  # not running: nothing to wait for
        say(f"{name}: not running; starting it with {capacity} job(s) at once.")
        return "restarted" if win.start_task(name) else "failed"
    if on_drain is not None:
        on_drain(name)
    try:
        sent = win.ctrl_c(pid)
    except OSError:  # #2387: WinError 6 from a background shell with no console must not end the whole run
        sent = False
    if not sent:
        say(f"{name}: could not ask it to stop (Ctrl+C failed). Its config says {capacity} now; "
            "it takes that when it next restarts. Nothing was stopped.")
        return "pending"
    say(f"{name}: asked to finish its jobs and stop; waiting up to {WAIT // 60} minutes. Capacity {have} -> {capacity}.")
    deadline = clock() + WAIT
    while win.is_alive(pid):
        if clock() >= deadline:
            say(f"{name}: still has jobs running after {WAIT // 60} minutes. NOT stopped. Its config says "
                f"{capacity} and applies at its next restart; run this command again later.")
            return "pending"
        sleep(POLL)
    if not win.start_task(name):
        say(f"{name}: stopped, but its task did not start again. Start 'ARVEX runner' by hand.")
        return "failed"
    say(f"{name}: restarted with {capacity} job(s) at once.")
    return "restarted"
