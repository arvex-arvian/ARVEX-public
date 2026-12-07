"""The office alarm's own checks (#1152): pure functions, like `office_checks`, which it builds on.

The alarm is a plain script run every 5 minutes (`scripts/office_alarm.py`). It runs the seven checks of
`office_checks` (thresholds there, not copied here) and the ones below: Gitea down, the office stopped (paused,
autopilot off, or no job started while tickets wait), the fast-lane runner offline (#1334), a runner idle, the merge
helper's log gone quiet, CI on main red and the review desk reviewing nothing (`alarm_checks_ci.py`), and, for
the copy on the other PC, DILSHAN unreachable. A part that couldn't be read is UNKNOWN, never "all fine".

Lines are fixed words and at most one number, like `office_checks.line`: never a title, label or runner name. The one
exception is the fast-lane runner's label (#1334): Dilshan's own OFFICE_FAST_RUNNER, a plain word the reader checks.

Split (#1765): the names, limits and `AlarmSnapshot` are in `alarm_checks_base.py`, the lines and the push in
`alarm_checks_text.py`. Both are re-exported here, so `alarm_checks.<name>` keeps working.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from .alarm_checks_base import (
    ALARM_IDS,
    ALL_IDS,
    ALWAYS_TOLD,
    BACKUP_OWNS_FOR,
    GITEA_DOWN_AFTER,
    HOST_DOWN_AFTER,
    MERGE_LOG_STALE_AFTER,
    OFFICE_IDLE_AFTER,
    QUEUE_WAIT_AFTER,
    QUEUE_WAIT_NAMES,
    RUNNER_IDLE_AFTER,
    RUNNER_ONLINE_WITHIN,
    TELL_AFTER_ALARM,
    URGENT_IDS,
    AlarmSnapshot,
)
from .alarm_checks_ci import main_red, reviews_paused
from .alarm_checks_text import MAX_LINES, alarm_text, line
from .office_checks import (
    QUEUED_JOBS,
    UNKNOWN,
    Problem,
    Result,
    queue_unknown,
    run_checks,
    waiting,
)

__all__ = ["ALARM_IDS", "ALL_IDS", "ALWAYS_TOLD", "BACKUP_OWNS_FOR", "GITEA_DOWN_AFTER", "HOST_DOWN_AFTER",
           "MAX_LINES", "MERGE_LOG_STALE_AFTER", "OFFICE_IDLE_AFTER", "QUEUE_WAIT_AFTER", "QUEUE_WAIT_NAMES",
           "RUNNER_IDLE_AFTER", "RUNNER_ONLINE_WITHIN",
           "TELL_AFTER_ALARM", "URGENT_IDS", "AlarmSnapshot", "alarm_text", "autopilot_off", "fast_runner_offline",
           "gitea_down", "host_unreachable", "line", "main_red", "merge_log_stale", "office_idle", "office_paused",
           "queue_wait", "reviews_paused", "run_alarm_checks", "runner_idle"]


def _minutes(delta: timedelta) -> int:
    return max(0, int(delta.total_seconds() // 60))


def gitea_down(s: AlarmSnapshot, now: datetime) -> Result:
    """Gitea doesn't answer. UNKNOWN while a backup.lock under BACKUP_OWNS_FOR old says the nightly backup stopped
    it on purpose (#1692), so the dump is never told as an outage; an older lock is a dead backup. The alarm tells
    it once it has lasted GITEA_DOWN_AFTER (TELL_AFTER_ALARM)."""
    if s.healthz_ok:
        return None
    if s.backup_since is not None and timedelta(0) <= now - s.backup_since < BACKUP_OWNS_FOR:
        return UNKNOWN
    return Problem("gitea_down", True, 0)


def office_paused(s: AlarmSnapshot, now: datetime) -> Result:
    if s.paused is None:
        return UNKNOWN
    return Problem("office_paused", True, 0) if s.paused else None


def autopilot_off(s: AlarmSnapshot, now: datetime) -> Result:
    if s.autopilot is None:
        return UNKNOWN
    return None if s.autopilot else Problem("autopilot_off", True, 0)


def office_idle(s: AlarmSnapshot, now: datetime) -> Result:
    """Tickets are queued, but no office job has started for OFFICE_IDLE_AFTER. The number is the minutes."""
    if s.queued_tickets is None or s.office.jobs is None:
        return UNKNOWN
    if s.queued_tickets <= 0:
        return None
    newest = max((j.created_at for j in s.office.jobs if j.status not in QUEUED_JOBS), default=None)
    if newest is not None and now - newest < OFFICE_IDLE_AFTER:
        return None
    return Problem("office_idle", True, _minutes(now - newest) if newest else _minutes(OFFICE_IDLE_AFTER))


def runner_idle(s: AlarmSnapshot, now: datetime) -> Result:
    """A watched runner is online and not busy while a job has waited RUNNER_IDLE_AFTER. Without busy/idle from
    Gitea this says nothing: `queue_stuck` is the fallback. The number is how many runners sit idle."""
    runners = s.office.runners
    if queue_unknown(s.office) or runners is None:
        return UNKNOWN
    if s.runner_busy is None:
        return None
    oldest = min((j.created_at for j in waiting(s.office)), default=None)
    if oldest is None or now - oldest < RUNNER_IDLE_AFTER:
        return None
    idle = sum(1 for r in runners if r.online and s.runner_busy.get(r.name_id) is False)
    return Problem("runner_idle", False, idle) if idle else None


def queue_wait(s: AlarmSnapshot, now: datetime) -> Result:
    """The longest real wait for a runner: from when a job last became waiting (Gitea's update time, so a re-queued
    job restarts its clock), not from its creation. A job with no usable time is skipped. The number is the
    minutes; the names are those of the jobs over the limit, longest wait first."""
    if queue_unknown(s.office):
        return UNKNOWN
    waits = sorted(((now - j.waiting_since, j) for j in waiting(s.office)
                    if j.waiting_since is not None), key=lambda w: w[0], reverse=True)
    if not waits or waits[0][0] < QUEUE_WAIT_AFTER:
        return None
    names = tuple(dict.fromkeys(j.name for wait, j in waits if wait >= QUEUE_WAIT_AFTER and j.name))
    return Problem("queue_wait", False, _minutes(waits[0][0]), names=names[:QUEUE_WAIT_NAMES])


def fast_runner_offline(s: AlarmSnapshot, now: datetime) -> Result:
    """Urgent (#1334): OFFICE_FAST_RUNNER is set, and no registered runner with that label has checked in within
    RUNNER_ONLINE_WITHIN, or none has the label at all. Only that runner can take the approver and merge jobs then,
    so merges stop. Not set: nothing to check. The alarm tells it once it has lasted RUNNER_OFFLINE_FOR."""
    if s.fast_label == "":
        return None
    if s.fast_label is None or s.office.runner_labels is None:
        return UNKNOWN
    up = any(s.fast_label in r.labels and r.last_seen is not None and now - r.last_seen <= RUNNER_ONLINE_WITHIN
             for r in s.office.runner_labels)
    return None if up else Problem("fast_runner_offline", True, 0, names=(s.fast_label,))


def merge_log_stale(s: AlarmSnapshot, now: datetime) -> Result:
    if s.merge_log_mtime is None:
        return UNKNOWN
    age = now - s.merge_log_mtime
    return Problem("merge_log_stale", False, _minutes(age)) if age >= MERGE_LOG_STALE_AFTER else None


def run_alarm_checks(s: AlarmSnapshot, now: datetime) -> dict[str, Result]:
    """Every check's result. With Gitea not answering, "Gitea is down" is the only result and the rest are
    UNKNOWN, so nothing else trips or clears while it is down."""
    if not s.healthz_ok:
        results: dict[str, Result] = {cid: UNKNOWN for cid in ALL_IDS if cid != "host_unreachable"}
        results["gitea_down"] = gitea_down(s, now)
        return results
    results = dict(run_checks(s.office, now))
    results["gitea_down"] = None
    for fn in (office_paused, autopilot_off, office_idle, fast_runner_offline, runner_idle, merge_log_stale,
               queue_wait, main_red, reviews_paused):
        results[fn.__name__] = fn(s, now)
    if isinstance(results["runner_idle"], Problem):
        # The same state said better: "a runner is idle while jobs wait", not also "the queue is stuck". UNKNOWN,
        # not None, so a queue_stuck told earlier isn't announced as back to normal in the same push.
        results["queue_stuck"] = UNKNOWN
    return results


def host_unreachable(answers: bool) -> dict[str, Result]:
    """The outside copy's only check: DILSHAN's Gitea answered or not."""
    return {"host_unreachable": None if answers else Problem("host_unreachable", True, 0)}
