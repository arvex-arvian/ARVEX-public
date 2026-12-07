"""The self-check's ids, thresholds, snapshot and shared helpers (#1246), split out of `self_checks` (#1709).

`self_checks` re-exports every name here. `OFF_ON_PURPOSE` stays there, so a patch on it still reaches the check.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from .office_checks import UNKNOWN, Result
from .self_checks_uploads import UPLOADS, Uploads

NO_CI_AFTER: Final = timedelta(hours=6)  # an open PR's newest commit with no CI run this long
NO_RELEASE_AFTER: Final = timedelta(hours=24)
LATE_FACTOR: Final = 3  # a timer is late after this many of its intervals, as in scripts/office_health.py
# The timer workflows that stopped on 28 Oct, and the minutes between their cron runs.
TIMERS: Final[dict[str, int]] = {"office-ci.yml": 30, "office-automerge.yml": 30, "office-conflicts.yml": 30,
                                 "office-release.yml": 15}
# The helper rewrites live_plan.json at the top of every loop, a minute apart plus its work, even with nothing to do.
# So a stale file means it has stopped, with or without a PR waiting. This leaves room for a slow loop of catch-ups.
HELPER_DOWN_AFTER: Final = timedelta(minutes=15)
# Its log moves only when something happens, so a quiet log alone proves nothing: it says nothing while it waits for CI.
# A PR ready for it that sits there, with the heartbeat fresh, means no approval is reaching it: merge_watch, which
# turns the label into an add-*.json file, has stopped (`merge_ready_at`).
HELPER_QUIET_AFTER: Final = timedelta(minutes=30)  # the log unchanged, and a PR ready to merge, this long
RELEASE: Final = "release_overdue"
COPY: Final = "copy_behind"  # Dilshan's running copy of ARVEX lags main (#1304)
COPY_BEHIND_MAX: Final = 10  # commits; more than this is a problem
COPY_OLDEST_MAX: Final = timedelta(hours=24)  # the oldest commit the copy lacks; older than this is a problem
HELPER: Final = "helper_quiet"
HELPER_DOWN: Final = "helper_down"
CLASH_PILE: Final = "clash_pile"
CLASH_PILE_OVER: Final = 5  # more open PRs than this labelled merge-conflict
CLASH_STUCK_AFTER: Final = timedelta(hours=2)  # labelled this long with no fixer run since
FIXER: Final = "office-conflicts.yml"
MAX_NAMES: Final = 6  # names in one line of a push
BACKUP: Final = "backup_failed_jobs"
# Gitea marks a job whose runner lost it as failed only after its zombie timeout, about 10 minutes, so a job the
# backup broke can show up this long after Gitea is back.
ZOMBIE_LAG: Final = timedelta(minutes=15)

WORKFLOW_FILE: Final = re.compile(r"[A-Za-z0-9._-]+\.ya?ml")
RUNNER_NAME: Final = re.compile(r"[A-Za-z0-9._-]{1,64}")
BACKUP_DAY: Final = re.compile(r"\d{4}-\d{2}-\d{2}")
_ID: Final = re.compile(rf"release_overdue|copy_behind|helper_quiet|helper_down|clash_pile|{UPLOADS}|pr_no_ci:\d{{1,7}}"
                        rf"|{BACKUP}:{BACKUP_DAY.pattern}|clash_stuck:\d{{1,7}}"
                        rf"|runner_unseen:{RUNNER_NAME.pattern}|(?:workflow_disabled|timer_late):{WORKFLOW_FILE.pattern}")


class _SelfIds:
    """The ids the saved state may hold: they name things, so they can't be one fixed list."""

    def __contains__(self, cid: object) -> bool:
        return isinstance(cid, str) and _ID.fullmatch(cid) is not None


SELF_IDS: Final = _SelfIds()


@dataclass(frozen=True)
class PrCi:
    """One open PR. `has_ci` None: couldn't be read. `head_at` is only read when there is no CI on the head."""

    number: int
    has_ci: bool | None
    head_at: datetime | None = None  # the head commit's time, or the PR's if that is later
    # Ready for the helper: approved, based on main, no clash, and the newest CI run on its head green. This is when
    # the last of those came true, as far as can be told. None: not ready.
    merge_ready_at: datetime | None = None
    clash: bool = False  # labelled merge-conflict
    clash_since: datetime | None = None  # when that label last went on; None: couldn't be read


@dataclass(frozen=True)
class RunnerSeen:
    """One row of Gitea's runner table. `last_seen` None: it has never checked in, so nothing can be said of it."""

    name: str
    last_seen: datetime | None


@dataclass(frozen=True)
class BackupNight:
    """The newest backup's window, and when each failed or cancelled job since `start` stopped."""

    day: str  # yyyy-mm-dd, as in backup-<day>.log
    start: datetime  # when it stopped Gitea (or began, if it never got that far)
    end: datetime  # when it had Gitea and the runners back
    failed: tuple[datetime, ...]


@dataclass(frozen=True)
class SelfSnapshot:
    """What one self-check read. None (or a timer left out) means that part couldn't be read."""

    workflows: Mapping[str, str] | None = None  # file name -> Gitea's state ("active" when it is on)
    prs: tuple[PrCi, ...] | None = None
    last_run: Mapping[str, datetime | None] | None = None  # timer file -> its newest run that wasn't cancelled
    release_at: datetime | None = None  # when the newest release was published
    release_due: bool | None = None  # the weekly release is due (scripts/release_due.py, #2298)
    release_due_at: datetime | None = None  # when it became due: a release is late only from then
    copy_behind: int | None = None  # commits on main the running copy lacks; None = couldn't be read
    copy_oldest_at: datetime | None = None  # when the oldest of them was made; None = couldn't be read
    helper_log_at: datetime | None = None  # when the merge helper's log last changed
    helper_beat_at: datetime | None = None  # when it last rewrote live_plan.json
    backup: BackupNight | None = None  # the last backup night; None = no window file or no database read
    uploads: Uploads | None = None  # cost logged vs cost artifacts saved (#1303); None: no cost cache, or unread


def _hours(delta: timedelta) -> int:
    return max(0, int(delta.total_seconds() // 3600))


def _minutes(delta: timedelta) -> int:
    return max(0, int(delta.total_seconds() // 60))


def _forget(results: dict[str, Result], kind: str) -> None:
    """A part that can't be read: what was open on it stays open, and nothing clears."""
    for cid in results:
        if cid.startswith(kind):
            results[cid] = UNKNOWN
