"""The office alarm's Gitea check, hourly self-check and rc check (moved out of scripts/office_alarm.py in #1772).

What it checks is in arvex/watch/alarm_checks.py (and office_checks.py for the thresholds the skill in ARVEX
uses too). One push per problem per hour, also across runs; one "Back to normal" push when a told problem
clears. The mode Dilshan sets by voice ("turn off office alerts") is read from data/office_alerts.json: "off"
silences everything except Gitea down and DILSHAN down. While ARVEX itself is polling (its last good poll under
10 minutes old) the seven checks it already tells are left to it.

Once an hour the same task also runs the office self-check (#1246, arvex/watch/self_checks.py): disabled workflows,
timers that stopped, open PRs with no CI on their newest commit, a release that is due and hasn't come, and from this
PC's own files the merge helper stopped and its log quiet with green approved PRs waiting (#1301), and jobs that
failed while the nightly backup had Gitea down (#1455: the backup's last-window.json and gitea.db, read only).
Each is told
once, not hourly, and once when it clears; its state is data/office_selfcheck.json. --dry-run always runs it.

Every run, on DILSHAN and in the --outside copy on PRIVATE, the rc check (#1121, arvex/watch/rc_warm.py) reads this
laptop's own Remote Control heartbeat, data/rc_heartbeat.json: two failed restarts in a row, or a beat over 5 minutes
old while keep-warm is on, is pushed once an hour, and once when it clears. Its state is data/office_rccheck.json.

scripts/office_alarm.py re-exports the functions here, so `from scripts.office_alarm import ...` keeps working.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from arvex.notify.channels import NtfyChannel
from arvex.watch.alarm_checks import (
    ALL_IDS,
    ALWAYS_TOLD,
    TELL_AFTER_ALARM,
    alarm_text,
    host_unreachable,
    run_alarm_checks,
)
from arvex.watch.office_checks import CHECK_IDS, UNKNOWN, queue_unknown, unrunnable
from arvex.watch.office_read import healthz_with_retry, read_alarm, read_self
from arvex.watch.office_state import TELL_ONCE, _iso, _time, decide_recovering, load_alarm_state, load_state
from arvex.watch.rc_warm import BEAT_FILE, ENV_SWITCH, RC_IDS, SETTING_FILE, keepwarm_on, rc_results, rc_text
from arvex.watch.rc_warm import read_beat as read_rc_beat
from arvex.watch.self_checks import SELF_IDS, UPLOADS, run_self_checks, self_text
from scripts.office_alarm_ci import cut_at_quiet_runs
from scripts.office_alarm_config import SELF_EVERY, _now
from scripts.office_alarm_push import _tell
from scripts.release_due import due_at

RC_STATE_FILE = "office_rccheck.json"  # this laptop's Remote Control keep-warm (#1121)
ARVEX_ALIVE_FOR = timedelta(minutes=10)  # ARVEX polled this recently: it tells the seven office_checks itself
OUTSIDE_RETRY_AFTER = 20.0


async def run_once(*, state_path: Path, now: datetime, probe: Callable[[], Awaitable[bool]],
                   channel: NtfyChannel | None, gitea: Any = None, alerts_path: Path | None = None,
                   merge_log: Path | None = None, outside: bool = False, dry_run: bool = False,
                   sleep: Callable[[float], Awaitable[None]] = asyncio.sleep, runner_db: Path | None = None,
                   backup_lock: Path | None = None) -> str:
    """One run: read, check, push at most once, save. Returns the line to print (ids and sent/skipped only).
    `runner_db` is Gitea's database, for the runners' labels (#1334). `backup_lock` is the nightly backup's
    backup.lock: while it is fresh, Gitea down is the backup's dump and is not told (#1692)."""
    state = load_alarm_state(state_path, ALL_IDS)
    mode = "all"
    office = ""
    if outside:
        up = await healthz_with_retry(probe, sleep, OUTSIDE_RETRY_AFTER)
        results: dict[str, Any] = host_unreachable(up)
    else:
        snapshot = cut_at_quiet_runs(await read_alarm(gitea, probe, sleep, merge_log, runner_db, backup_lock, now))
        results = run_alarm_checks(snapshot, now)
        if snapshot.healthz_ok and snapshot.office.unreadable():
            office = "office: unreadable (the token can't read it?); "  # else a dead token looks like a quiet office
        elif snapshot.healthz_ok and queue_unknown(snapshot.office):
            office = "queue: unknown; "  # never 0 (#1334)
        elif snapshot.healthz_ok and (left_out := unrunnable(snapshot.office)):
            office = f"queue: unrunnable: {left_out}; "
        if snapshot.healthz_ok and results["fast_runner_offline"] is UNKNOWN:
            office += "fast lane: unknown; "  # set but unjudgeable (#1334): else it looks like the runner is fine
        if snapshot.healthz_ok and results["main_red"] is UNKNOWN:
            office += "main ci: unknown; "  # else a filter Gitea ignored would look like a green main
        if snapshot.healthz_ok and results["reviews_paused"] is UNKNOWN:
            office += "review desk: unknown; "  # e.g. too many runs to read: else a stall under load looks fine
        alerts = load_state(alerts_path)
        mode = alerts["mode"]
        last_ok = _time(alerts["last_ok"])
        if last_ok is not None and timedelta(0) <= now - last_ok < ARVEX_ALIVE_FOR:
            for cid in CHECK_IDS:  # ARVEX is alive and tells these itself: hand over what the alarm had on them
                results[cid] = UNKNOWN
                state["problems"].pop(cid, None)  # quietly, or a "Back to normal" would come hours late
    tell, recovered, new = decide_recovering(results, state, mode, now, False, recover=True,
                                             tell_after=TELL_AFTER_ALARM, always=ALWAYS_TOLD)
    new["last_run"] = _iso(now)
    summary = (f"{office}problems: {', '.join(sorted(p.id for p in tell)) or 'none'}; "
               f"back to normal: {', '.join(sorted(recovered)) or 'none'}")
    return await _tell(state_path, state, new, tell, recovered, summary, alarm_text, channel, dry_run)


async def rc_check(*, state_path: Path, beat_path: Path, setting_path: Path, env_switch: str | None, now: datetime,
                   channel: NtfyChannel | None, alerts_path: Path | None = None, dry_run: bool = False) -> str:
    """This laptop's Remote Control keep-warm (#1121), from its own heartbeat file: two failed restarts in a row, or a
    beat over 5 minutes old while keep-warm is on. One push per problem per hour, and "Back to normal". Read only:
    it never starts anything (scripts/rc_keepwarm.py does)."""
    state = load_alarm_state(state_path, RC_IDS)
    beat = read_rc_beat(beat_path)
    results = rc_results(beat, now, keepwarm_on(env_switch, setting_path))
    tell, recovered, new = decide_recovering(results, state, load_state(alerts_path)["mode"], now, False,
                                             recover=True)
    new["last_run"] = _iso(now)
    unread = "rc unknown; " if beat is None else ""  # no file: keep-warm isn't installed here, or its path is wrong
    summary = (f"rc check: {unread}problems: {', '.join(sorted(p.id for p in tell)) or 'none'}; "
               f"back to normal: {', '.join(sorted(recovered)) or 'none'}")
    return await _tell(state_path, state, new, tell, recovered, summary, rc_text, channel, dry_run)


async def _rc(data: Path, channel: NtfyChannel | None, alerts_path: Path | None, dry_run: bool) -> str:
    return await rc_check(state_path=data / RC_STATE_FILE, beat_path=data / BEAT_FILE,
                          setting_path=data / SETTING_FILE, env_switch=os.environ.get(ENV_SWITCH), now=_now(),
                          channel=channel, alerts_path=alerts_path, dry_run=dry_run)


async def self_check(*, state_path: Path, now: datetime, gitea: Any, channel: NtfyChannel | None,
                     alerts_path: Path | None = None, dry_run: bool = False, copy: Path | None = None,
                     helper_log: Path | None = None, helper_beat: Path | None = None,
                     backup_window: Path | None = None, gitea_db: Path | None = None,
                     cost_cache: Path | None = None) -> str | None:
    """The hourly self-check. None when its hour isn't up, else the line to print (ids and sent/skipped only).
    `copy` is the running copy of ARVEX whose lag behind main is reported as `behind:N` (#1304)."""
    state = load_alarm_state(state_path, SELF_IDS)
    for part in ("problems", "cooldown"):  # the runners moved to the local check (#1378): hand them over quietly
        for cid in [c for c in state[part] if c.startswith("runner_unseen:")]:
            del state[part][cid]
    last = _time(state["last_run"])
    if not dry_run and last is not None and timedelta(0) <= now - last < SELF_EVERY:
        return None
    snapshot = await read_self(gitea, now, due_at, copy, helper_log, helper_beat, backup_window, gitea_db,
                               cost_cache)
    results = run_self_checks(snapshot, now, state["problems"])
    tell, recovered, new = decide_recovering(results, state, load_state(alerts_path)["mode"], now, False,
                                             recover=True, repeat_after=TELL_ONCE)
    new["last_run"] = _iso(now)
    unread = "" if snapshot.workflows is not None and snapshot.prs is not None else "some parts unreadable; "
    if (helper_log and snapshot.helper_log_at is None) or (helper_beat and snapshot.helper_beat_at is None):
        unread += "helper unknown; "  # else a wrong path looks like everything is running
    if backup_window and snapshot.backup is None:
        unread += "backup unknown; "
    if cost_cache and results[UPLOADS] is UNKNOWN:
        unread += "uploads unknown; "  # else a wrong path or a stale cache looks like every upload worked
    behind = "UNKNOWN" if snapshot.copy_behind is None else snapshot.copy_behind
    summary = (f"self-check: {unread}behind:{behind}; problems: {', '.join(sorted(p.id for p in tell)) or 'none'}; "
               f"back to normal: {', '.join(sorted(recovered)) or 'none'}")
    return await _tell(state_path, state, new, tell, recovered, summary, self_text, channel, dry_run)
