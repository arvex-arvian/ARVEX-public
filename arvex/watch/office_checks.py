"""The office watchdog's health checks, ported as pure functions for ARVEX's own office alerts (#1022).

Each check takes an `OfficeSnapshot` and the time, and answers a `Problem`, None (all fine) or `UNKNOWN` (the
part it needs couldn't be read, so it can't tell; never "all fine"). No I/O, no clock, no Claude call.

The thresholds are named constants below and follow the watchdog (C:\\gitea\\office-tools\\office_checks.py on the
PC, not in this repo), as the approver listed them on PR #1046. Lines are fixed words and one number (`LINES`,
signed off by the conversation-designer on #1022): never a title, label, runner name, PR number, money or client name.

Split (#1709): the ids, thresholds and facts live in `office_checks_facts.py`, the lines in `office_checks_lines.py`.
Both are re-exported here, so `office_checks.<name>` keeps working.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from .office_checks_facts import (  # noqa: F401
    APPROVED_UNMERGED_AFTER,
    CHECK_IDS,
    CLASHES_IGNORED,
    CLASHES_OVER,
    MERGES_RATE_WINDOW,
    MERGES_SLOW_SHARE,
    MERGES_SLOW_WINDOW,
    MERGES_SLOW_WINDOW_HOURS,
    MERGES_STOPPED_AFTER,
    QUEUE_LONG_OVER,
    QUEUED_JOBS,
    RUNNER_OFFLINE_FOR,
    RUNNING_JOB,
    TELL_AFTER,
    UNKNOWN,
    WATCHED_RUNNERS,
    CheckId,
    JobFacts,
    MergedFacts,
    OfficeSnapshot,
    PrFacts,
    Problem,
    Result,
    RunnerFacts,
    RunnerLabels,
)
from .office_checks_lines import _WINDOW_WORD, MAX_LINES, _cap, alert_text, line  # noqa: F401


def _minutes(delta: timedelta) -> int:
    return max(0, int(delta.total_seconds() // 60))


def runnable(s: OfficeSnapshot, j: JobFacts) -> bool:
    """Whether some registered runner has all of the job's labels (Gitea's own rule). With either side not known it
    counts as runnable, also when one runner's labels couldn't be read: when in doubt the job still holds the queue,
    as in the office manager (#1354)."""
    if not j.labels or not s.runner_labels or any(not r.labels for r in s.runner_labels):
        return True
    return any(j.labels <= r.labels for r in s.runner_labels)


def waiting(s: OfficeSnapshot) -> list[JobFacts]:
    """The listed jobs waiting for a runner that a runner can take. A job asking for a label no runner has (say
    macos-latest) waits forever, so it says nothing about a long or stuck queue (#1334)."""
    return [j for j in s.jobs or () if j.status in QUEUED_JOBS and runnable(s, j)]


def unrunnable(s: OfficeSnapshot) -> int:
    return sum(1 for j in s.jobs or () if j.status in QUEUED_JOBS and not runnable(s, j))


def queue_unknown(s: OfficeSnapshot) -> bool:
    """The jobs, or the queued ones among them, couldn't be read: the queue is never taken as empty then."""
    return s.jobs is None or s.queued_more is None


def merges_stopped(s: OfficeSnapshot, now: datetime) -> Result:
    """Urgent: nothing merged for MERGES_STOPPED_AFTER while the test queue isn't empty."""
    if s.merged_at is None or queue_unknown(s):
        return UNKNOWN
    if not waiting(s) and not s.queued_more:
        return None  # nothing waiting in the test queue: quiet, not stuck
    newest = max(s.merged_at, default=None)
    if newest is None:  # nothing merged on the page we read: at least the whole slow window
        return Problem("merges_stopped", True, _minutes(MERGES_SLOW_WINDOW))
    if now - newest < MERGES_STOPPED_AFTER:
        return None
    return Problem("merges_stopped", True, _minutes(now - newest))


def merges_slow(s: OfficeSnapshot, now: datetime) -> Result:
    """PRs are open and either sign shows, as the watchdog checks it (#1060): nothing merged for
    MERGES_STOPPED_AFTER, or under half the last day's merge rate in the last MERGES_SLOW_WINDOW. The day is
    counted from the page of closed PRs we read, so it can only be too low: that makes the rate sign rarer, never
    early. When both show, the minutes since the last merge are told (`idle`), the more concrete of the two."""
    if s.merged_at is None or s.open_prs is None:
        return UNKNOWN
    if not s.open_prs:
        return None  # nothing open to merge: quiet, not slow
    newest = max(s.merged_at, default=None)
    if newest is None:  # nothing merged on the page we read: at least the whole slow window
        return Problem("merges_slow", False, _minutes(MERGES_SLOW_WINDOW), idle=True)
    if now - newest >= MERGES_STOPPED_AFTER:
        return Problem("merges_slow", False, _minutes(now - newest), idle=True)
    day = sum(1 for m in s.merged_at if now - m <= MERGES_RATE_WINDOW)
    recent = sum(1 for m in s.merged_at if now - m <= MERGES_SLOW_WINDOW)
    expected = day * (MERGES_SLOW_WINDOW / MERGES_RATE_WINDOW)
    return Problem("merges_slow", False, recent) if recent < MERGES_SLOW_SHARE * expected else None


def queue_long(s: OfficeSnapshot, now: datetime) -> Result:
    """More than QUEUE_LONG_OVER jobs a runner can take wait for one; those past the page read count too."""
    if queue_unknown(s):
        return UNKNOWN
    queued = len(waiting(s)) + (s.queued_more or 0)
    return Problem("queue_long", False, queued, unrunnable=unrunnable(s)) if queued > QUEUE_LONG_OVER else None


def queue_stuck(s: OfficeSnapshot, now: datetime) -> Result:
    """Jobs wait for a runner and none is running. The number is the oldest one's wait in minutes."""
    if queue_unknown(s):
        return UNKNOWN
    oldest = min((j.created_at for j in waiting(s)), default=None)
    if oldest is None or any(j.status == RUNNING_JOB for j in s.jobs or ()):
        return None
    return Problem("queue_stuck", False, _minutes(now - oldest), unrunnable=unrunnable(s))


def approved_unmerged(s: OfficeSnapshot, now: datetime) -> Result:
    if s.open_prs is None:
        return UNKNOWN
    late = sum(1 for p in s.open_prs if p.approved and p.approved_since is not None
               and now - p.approved_since >= APPROVED_UNMERGED_AFTER)
    return Problem("approved_unmerged", False, late) if late else None


def pr_conflicts(s: OfficeSnapshot, now: datetime) -> Result:
    if s.open_prs is None:
        return UNKNOWN
    clashing = sum(1 for p in s.open_prs if p.mergeable is False and p.number not in CLASHES_IGNORED)
    return Problem("pr_conflicts", False, clashing) if clashing > CLASHES_OVER else None


def runner_offline(s: OfficeSnapshot, now: datetime) -> Result:
    """Urgent: a test runner (WATCHED_RUNNERS, picked out by the reader) is offline. Gitea itself being
    unreachable is UNKNOWN, never this. The skill tells it once it has lasted RUNNER_OFFLINE_FOR (TELL_AFTER)."""
    if s.runners is None:
        return UNKNOWN
    offline = sum(1 for r in s.runners if not r.online)
    return Problem("runner_offline", True, offline) if offline else None


CHECKS = {"merges_stopped": merges_stopped, "merges_slow": merges_slow, "queue_long": queue_long,
          "queue_stuck": queue_stuck, "approved_unmerged": approved_unmerged, "pr_conflicts": pr_conflicts,
          "runner_offline": runner_offline}


def run_checks(s: OfficeSnapshot, now: datetime) -> dict[CheckId, Result]:
    """Every check's result. A stopped office is only told as stopped, not also as slow."""
    results: dict[CheckId, Result] = {cid: CHECKS[cid](s, now) for cid in CHECK_IDS}
    if isinstance(results["merges_stopped"], Problem):
        results["merges_slow"] = None
    return results
