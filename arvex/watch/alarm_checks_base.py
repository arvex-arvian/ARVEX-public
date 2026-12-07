"""The office alarm's names, limits and what one run read (#1152).

Split out of `alarm_checks.py` (#1765), which re-exports every name here. Thresholds of the seven `office_checks`
checks stay there, not copied here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from .alarm_checks_ci import CI_IDS, MainCi, ReviewRun
from .office_checks import CHECK_IDS, RUNNER_OFFLINE_FOR, TELL_AFTER, OfficeSnapshot

OFFICE_IDLE_AFTER: Final = timedelta(minutes=30)  # tickets queued and no office job started this long
QUEUE_WAIT_AFTER: Final = timedelta(minutes=20)  # a job has waited this long for a runner (#1432)
QUEUE_WAIT_NAMES: Final = 3
RUNNER_IDLE_AFTER: Final = RUNNER_OFFLINE_FOR  # a runner idle while a job has waited this long
MERGE_LOG_STALE_AFTER: Final = timedelta(minutes=15)
HOST_DOWN_AFTER: Final = timedelta(minutes=10)  # the copy on the other PC waits longer, so DILSHAN speaks first
RUNNER_ONLINE_WITHIN: Final = timedelta(minutes=1)  # Gitea's own rule: a runner not seen for a minute is offline
GITEA_DOWN_AFTER: Final = timedelta(minutes=5)  # a blip, or the watchdog's restart, says nothing (#1692)
BACKUP_OWNS_FOR: Final = timedelta(minutes=60)  # a backup.lock this young: the backup has Gitea stopped on purpose

ALARM_IDS: Final = ("gitea_down", "host_unreachable", "office_paused", "autopilot_off", "office_idle",
                    "fast_runner_offline", "runner_idle", "merge_log_stale", "queue_wait", *CI_IDS)
ALL_IDS: Final = frozenset(CHECK_IDS) | frozenset(ALARM_IDS)
# Told even when Dilshan said "turn off office alerts": the office is gone, or the machine it runs on is.
ALWAYS_TOLD: Final = ("gitea_down", "host_unreachable")
URGENT_IDS: Final = frozenset({"gitea_down", "host_unreachable", "office_paused", "autopilot_off", "office_idle",
                               "fast_runner_offline"})
TELL_AFTER_ALARM: Final[dict[str, timedelta]] = {**TELL_AFTER, "host_unreachable": HOST_DOWN_AFTER,
                                                 "fast_runner_offline": RUNNER_OFFLINE_FOR,
                                                 "gitea_down": GITEA_DOWN_AFTER}


@dataclass(frozen=True)
class AlarmSnapshot:
    """What one run read. None means the part couldn't be read (or isn't set), so its check is UNKNOWN."""

    healthz_ok: bool  # Gitea answered /api/healthz (after one retry inside the run)
    office: OfficeSnapshot = OfficeSnapshot()
    paused: bool | None = None  # an open issue labelled office-paused
    autopilot: bool | None = None  # OFFICE_AUTOPILOT; None when the token can't read it
    queued_tickets: int | None = None  # open office-queue issues that are not in review
    runner_busy: dict[int, bool] | None = None  # watched runners by id, if Gitea says
    merge_log_mtime: datetime | None = None  # None: not set, or unreadable
    fast_label: str | None = ""  # OFFICE_FAST_RUNNER (#1334): "" not set (Gitea says 404), None can't be read
    backup_since: datetime | None = None  # the nightly backup's backup.lock start (#1692); None: no lock
    main_ci: MainCi | None = None  # CI on main (alarm_checks_ci)
    review_runs: tuple[ReviewRun, ...] | None = None  # the desk's newest runs; cut at the newest quiet-hours skip
    prs_waiting: int | None = None  # open, ready PRs with no verdict label yet
    quiet_setting: str | None = None  # OFFICE_QUIET_HOURS: "" not set (the workflows' default), None unreadable
