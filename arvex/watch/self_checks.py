"""The office self-check (#1246): is the office's own machinery still switched on and doing its job?

The office stalled for days without a word: workflows disabled, timers stopped, no release. The office alarm
(`scripts/office_alarm.py`) runs these once an hour, next to its five-minute checks. Pure functions, like
`alarm_checks`: a part that couldn't be read is UNKNOWN, never "all fine".

The merge helper is watched from this PC, not through Gitea (#1301): nothing restarts it. So the snapshot also carries
the helper's heartbeat and its log's age. A missing file is UNKNOWN too, which is what tests and other PCs see. The
runners moved to the five-minute local check (#1378, `local_checks.py`); `runner_unseen:` ids still load from an old
state file, so the alarm can drop them quietly.

The nightly Gitea backup (#1455) writes the times it had Gitea stopped to C:\\gitea\\backups\\last-window.json. Any job
that failed or was cancelled from then until ZOMBIE_LAG after the backup ended counts as failed by it
(`backup_failed_jobs:<day>`): Gitea's database can't tell a lost connection from a red test, so this errs on the
side of telling.

The merge queue's guard (#1476): more than 5 open PRs labelled `merge-conflict` (`clash_pile`), or one PR that has
carried the label for 2 hours with no conflict-fixer run since it went on (`clash_stuck:1463`).

Each workflow, timer and PR is its own problem (`workflow_disabled:release.yml`, `pr_no_ci:1148`), so a second
one going wrong is news while the first is still open. Unlike the alarm's other lines these name the workflow file or
PR number, because the push is what Dilshan acts on; all are checked for shape first (`SELF_IDS`), and titles
and branch names never reach here.

Split (#1709): the ids, thresholds and snapshot live in `self_checks_base.py`, the merge helper and clash checks in
`self_checks_merge.py`, the push text in `self_checks_text.py`. All are re-exported here. `OFF_ON_PURPOSE` and the
workflow check stay in this module, so a patch on `self_checks.OFF_ON_PURPOSE` still takes effect.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Final

from .office_checks import CLASHES_IGNORED, UNKNOWN, Problem, Result  # noqa: F401
from .self_checks_base import (  # noqa: F401
    _ID,
    BACKUP,
    BACKUP_DAY,
    CLASH_PILE,
    CLASH_PILE_OVER,
    CLASH_STUCK_AFTER,
    COPY,
    COPY_BEHIND_MAX,
    COPY_OLDEST_MAX,
    FIXER,
    HELPER,
    HELPER_DOWN,
    HELPER_DOWN_AFTER,
    HELPER_QUIET_AFTER,
    LATE_FACTOR,
    MAX_NAMES,
    NO_CI_AFTER,
    NO_RELEASE_AFTER,
    RELEASE,
    RUNNER_NAME,
    SELF_IDS,
    TIMERS,
    WORKFLOW_FILE,
    ZOMBIE_LAG,
    BackupNight,
    PrCi,
    RunnerSeen,
    SelfSnapshot,
    _forget,
    _hours,
    _minutes,
    _SelfIds,
)
from .self_checks_merge import _clashes, _helper, _helper_down
from .self_checks_text import _names, _of, self_text  # noqa: F401
from .self_checks_uploads import UPLOAD_WINDOW, UPLOADS, Uploads, check_uploads  # noqa: F401

# Workflows that are meant to be off, so a push about them is noise. Empty: Dilshan wants every workflow on (#1245).
OFF_ON_PURPOSE: Final[frozenset[str]] = frozenset()


def _workflows(s: SelfSnapshot, results: dict[str, Result]) -> set[str]:
    if s.workflows is None:
        _forget(results, "workflow_disabled:")
        return set()
    off = {name for name, state in s.workflows.items() if state != "active" and name not in OFF_ON_PURPOSE}
    for name in off:
        results[f"workflow_disabled:{name}"] = Problem(f"workflow_disabled:{name}", True, 0)
    return off


def _timers(s: SelfSnapshot, now: datetime, off: set[str], results: dict[str, Result]) -> None:
    for name, minutes in TIMERS.items():
        cid = f"timer_late:{name}"
        if name in off or s.last_run is None or name not in s.last_run:
            results[cid] = UNKNOWN  # switched off says it better; unread says nothing
            continue
        newest = s.last_run[name]
        late = newest is None or now - newest >= timedelta(minutes=minutes * LATE_FACTOR)
        results[cid] = Problem(cid, True, 0) if late else None


def _prs(s: SelfSnapshot, now: datetime, results: dict[str, Result]) -> None:
    if s.prs is None:
        _forget(results, "pr_no_ci:")
        return
    for pr in s.prs:
        cid = f"pr_no_ci:{pr.number}"
        if pr.has_ci:
            results[cid] = None
        elif pr.has_ci is None or pr.head_at is None or now - pr.head_at < NO_CI_AFTER:
            results[cid] = UNKNOWN  # a new commit still inside its six hours isn't "CI has run" either
        else:
            results[cid] = Problem(cid, False, _hours(now - pr.head_at))


def _release(s: SelfSnapshot, now: datetime) -> Result:
    if s.release_at is None:
        return UNKNOWN
    if now - s.release_at < NO_RELEASE_AFTER:
        return None
    if s.release_due is None:
        return UNKNOWN
    if s.release_due_at is not None and now - s.release_due_at < NO_RELEASE_AFTER:
        return None  # due only lately (Monday 10am, or a clean nightly after it): the release hasn't had its day yet
    since = s.release_due_at or s.release_at  # #2212: the age the health report gives too, from when it became due
    return Problem(RELEASE, False, _hours(now - since)) if s.release_due else None


def _copy(s: SelfSnapshot, now: datetime) -> Result:
    """Never "fine" when the count (or, for a small count, the age) couldn't be read."""
    if s.copy_behind is None:
        return UNKNOWN
    if s.copy_behind == 0:
        return None
    if s.copy_behind > COPY_BEHIND_MAX:
        return Problem(COPY, False, s.copy_behind)
    if s.copy_oldest_at is None:
        return UNKNOWN
    return Problem(COPY, False, s.copy_behind) if now - s.copy_oldest_at > COPY_OLDEST_MAX else None


def _backup(s: SelfSnapshot, now: datetime, results: dict[str, Result]) -> None:
    """Jobs that failed while the last backup had Gitea down. The number is how many. An older night's problem clears
    only on a clean night, so a second bad night never reads as "back to normal"."""
    night = s.backup
    if night is None:
        _forget(results, f"{BACKUP}:")
        return
    failed = sum(1 for at in night.failed if night.start <= at <= night.end + ZOMBIE_LAG)
    if not failed and now < night.end + ZOMBIE_LAG:
        _forget(results, f"{BACKUP}:")  # Gitea may not have marked the lost jobs yet
        results[f"{BACKUP}:{night.day}"] = UNKNOWN
        return
    if failed:
        _forget(results, f"{BACKUP}:")
    results[f"{BACKUP}:{night.day}"] = Problem(f"{BACKUP}:{night.day}", False, failed) if failed else None


def run_self_checks(s: SelfSnapshot, now: datetime, known: Iterable[str] = ()) -> dict[str, Result]:
    """Every result. `known` is what the saved state has open: a problem no longer seen is cleared, which is how a
    closed PR or a deleted workflow stops being a problem."""
    results: dict[str, Result] = {cid: None for cid in known}
    off = _workflows(s, results)
    _timers(s, now, off, results)
    _prs(s, now, results)
    _clashes(s, now, results)
    results[RELEASE] = _release(s, now)
    results[COPY] = _copy(s, now)
    results[HELPER_DOWN] = _helper_down(s, now)
    # A helper that is down says it better, and its queue says nothing about merge_watch.
    results[HELPER] = UNKNOWN if isinstance(results[HELPER_DOWN], Problem) else _helper(s, now)
    _backup(s, now, results)
    results[UPLOADS] = check_uploads(s.uploads, now)
    return results
