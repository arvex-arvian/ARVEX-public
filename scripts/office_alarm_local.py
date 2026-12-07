"""The office alarm's five-minute local check (moved out of scripts/office_alarm.py in #1772).

Every run, also while Gitea is down, the local check (#1378, arvex/watch/local_checks.py) reads this PC's files: the
office Claude settings file (valid JSON with its expected keys; read only, no value is ever printed), the bug watch
feed's age, the age of HQ's data.json (over 20 minutes, or missing, is pushed; #1441), and each runner's last
check-in. A feed or runner that is down gets its existing scheduled task started with
`schtasks /Run`, from the fixed list RESTARTABLE only, at most once every 30 minutes; a start that fails, or a thing
still down on the next run, is pushed. ARVEX_OFFICE_RESTART=off starts nothing; --dry-run starts nothing. While the
Docker guard has the runners paused (its docker_guard_state.json in the office tools folder, #1648), they are left
stopped and not pushed as down: only the guard starts them again.
Its state is data/office_localcheck.json, and the start times data/office_restarts.json.

scripts/office_alarm.py re-exports every name here, so `from scripts.office_alarm import ...` keeps working.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from arvex.notify.channels import NtfyChannel
from arvex.watch.local_checks import (
    LOCAL_IDS,
    RESTARTABLE,
    hold_paused_runners,
    local_text,
    restart_results,
    restarts_due,
    run_local_checks,
    tries_left,
)
from arvex.watch.office_read import read_local
from arvex.watch.office_state import (
    TELL_ONCE,
    _iso,
    _time,
    decide_recovering,
    load_alarm_state,
    load_state,
    save_atomic,
)
from scripts.office_alarm_push import _tell


def _load_runner_pause() -> Any:
    """scripts/office-pc/runner_pause.py, the check every runner start asks first (#1648). Loaded by path: office-pc
    is copied to C:\\gitea\\office-tools as loose files, not a package."""
    path = Path(__file__).resolve().parent / "office-pc" / "runner_pause.py"
    spec = importlib.util.spec_from_file_location("runner_pause", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runners_may_run = _load_runner_pause().runners_may_run
Starter = Callable[[str], Awaitable[bool]]  # starts one scheduled task by name; True when it started


async def local_check(*, state_path: Path, tries_path: Path, now: datetime, gitea_up: bool,
                      channel: NtfyChannel | None, alerts_path: Path | None = None, dry_run: bool = False,
                      settings: Path | None = None, feed: Path | None = None, runner_db: Path | None = None,
                      hq: Path | None = None, start: Starter | None = None, guard_state: Path | None = None) -> str:
    """The five-minute local check (#1378): settings file, bug watch feed, HQ's data age (#1441), runners, and a
    restart of what is down. `start` None: restarts are off. `guard_state` is docker_guard.py's state file: while it
    holds a pause, this PC's runners are neither started nor pushed as down (#1648). The line to print holds ids,
    keys and sent/skipped only."""
    state = load_alarm_state(state_path, LOCAL_IDS)
    tried = _load_tries(tries_path)
    snapshot = await read_local(settings, feed, runner_db, gitea_up, hq)
    results = run_local_checks(snapshot, now, state["problems"])
    held = ""
    if guard_state is not None:
        may_run, why = await asyncio.to_thread(runners_may_run, guard_state)
        if not may_run and (down := hold_paused_runners(results)):
            held = f"runner start skipped: {why}: {', '.join(down)}; "
    due = restarts_due(results, tried, now)
    started: dict[str, bool] = {}
    if start is not None and not dry_run:
        for key in due:  # one at a time, one try each: three tries of START_TIMEOUT fit in LOCAL_TIMEOUT
            started[key] = await start(RESTARTABLE[key])
    results.update(restart_results(results, tried, started))
    tries = tries_left(results, {**tried, **{key: now for key in started}}, now)
    if tries != tried and not dry_run:
        try:
            save_atomic(tries_path, json.dumps({"v": 1, "tried": {k: _iso(t) for k, t in tries.items()}}))
        except OSError:
            print("Couldn't save the restart tries")  # a missed save only means one extra try
    tell, recovered, new = decide_recovering(results, state, load_state(alerts_path)["mode"], now, False,
                                             recover=True, repeat_after=TELL_ONCE)
    new["last_run"] = _iso(now)
    parts = (("settings", snapshot.settings), ("feed", snapshot.feed_at),
             ("runners", snapshot.runners if gitea_up else None))
    unread = "".join(f"{part} unknown; " for part, value in parts if value is None)  # else a wrong path looks fine
    if not due:
        restarts = "none"
    elif dry_run or start is None:
        restarts = f"{'dry run' if dry_run else 'off'}, would start {', '.join(due)}"
    else:
        restarts = ", ".join(f"{key} {'started' if ok else 'failed'}" for key, ok in started.items())
    summary = (f"local check: {unread}problems: {', '.join(sorted(p.id for p in tell)) or 'none'}; "
               f"back to normal: {', '.join(sorted(recovered)) or 'none'}; {held}restarts: {restarts}")
    return await _tell(state_path, state, new, tell, recovered, summary, local_text, channel, dry_run)


def _load_tries(path: Path) -> dict[str, datetime]:
    """When each key of RESTARTABLE was last started. A missing or broken file is no tries: at worst one extra."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    tried = data.get("tried") if isinstance(data, dict) and data.get("v") == 1 else None
    if not isinstance(tried, dict):
        return {}
    return {key: when for key, value in tried.items() if key in RESTARTABLE and (when := _time(value)) is not None}
