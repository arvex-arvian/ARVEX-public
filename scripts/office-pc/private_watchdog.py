"""PRIVATE's runner comes back by itself when it dies or never started (#2358).

On 3 Dec PRIVATE's runner stopped at 6:44am and stayed down for more than 7 hours: private_pause.py started it only
after its own pause, so a runner that died while "running" (or after a reboot) was left down. Each minute that
private_pause.tick() wants jobs (capacity above 0, not paused, not draining) it calls `look()`. With no runner process
there, that starts the "ARVEX runner" task, unless something holds the runners on purpose:
- the Docker guard's pause (`runner_pause.runners_may_run`, lesson 30);
- the battery guard's pause of PRIVATE (`battery_guard_state.json` next to this file).
A hold is logged once per spell, not every minute.

Backoff, so a broken runner can't flap: at most one start every 5 minutes. After 3 starts in a row that didn't leave
a runner running it logs "watchdog gave up" once and tries every 30 minutes. A runner seen running resets this.
Its state sits in private_pause_state.json under `watchdog`. Nothing here stops, ends or kills anything.
"""
from __future__ import annotations

import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # loaded by file path, not as a package
from private_pause_config import RUNNER  # noqa: E402 - sits next to this file

BATTERY_STATE = HERE / "battery_guard_state.json"  # written by battery_guard.py when it runs here
EVERY = 5 * 60  # at most one watchdog start this often
TRIES = 3  # failed starts in a row before it gives up
GAVE_UP_EVERY = 30 * 60  # after giving up: one start this often


def battery_hold(name: str, path: pathlib.Path | None = None) -> str | None:
    """Why the battery guard holds `name`, or None. No file or a broken one holds nothing (the guard says so itself)."""
    try:
        st = json.loads((path or BATTERY_STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if isinstance(st, dict) and st.get("paused_by") and name in (st.get("runners") or []):
        return f"battery guard paused ({st['paused_by']})"
    return None


def look(st: dict, now: float, pid: int | None, start, log, may_run, battery: pathlib.Path | None = None) -> bool:
    """One look at a runner that should run: `pid` is its process, None when it isn't running. `start()` starts its
    task and returns True when Windows took it. Returns True when it started the runner this minute."""
    wd = dict(st.get("watchdog") or {})
    if pid is not None:  # up: the next outage starts with a clean slate
        if wd.get("gave_up"):
            log("runner is running again: watchdog back to every 5 minutes")
        st.pop("watchdog", None)
        return False
    free, why = may_run(log=log)
    why = None if free else why
    why = why or battery_hold(RUNNER, battery)
    if why:
        if wd.get("held") != why:
            log(f"runner was not running: left stopped ({why})")
        wd["held"] = why
        st["watchdog"] = wd
        return False
    wd.pop("held", None)
    tries = wd.get("tries", 0)
    if tries >= TRIES and not wd.get("gave_up"):
        log(f"watchdog gave up after {tries} starts that did not stay up; trying every {GAVE_UP_EVERY // 60} minutes")
        wd["gave_up"] = True
    wait = GAVE_UP_EVERY if wd.get("gave_up") else EVERY
    if isinstance(wd.get("at"), (int, float)) and now - wd["at"] < wait:
        st["watchdog"] = wd
        return False
    ok = start()
    wd.update(at=now, tries=tries + 1)
    st["watchdog"] = wd
    log("runner was not running: started it (watchdog)" if ok
        else "runner was not running: could not start its task (watchdog)")
    return ok
