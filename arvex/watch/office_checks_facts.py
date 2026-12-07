"""The office checks' ids, thresholds and the facts they read (#1022), split out of `office_checks` (#1709).

`office_checks` re-exports every name here, so `from arvex.watch.office_checks import X` keeps working.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, Literal

CheckId = Literal["merges_stopped", "merges_slow", "queue_long", "queue_stuck",
                  "approved_unmerged", "pr_conflicts", "runner_offline"]
CHECK_IDS: Final[tuple[CheckId, ...]] = ("merges_stopped", "runner_offline", "merges_slow", "queue_long",
                                         "queue_stuck", "approved_unmerged", "pr_conflicts")  # urgent first

# The watchdog's thresholds (the approved-PR one is the runbook's "within 30 minutes").
MERGES_STOPPED_AFTER: Final = timedelta(minutes=45)  # nothing merged this long while jobs wait for a runner
MERGES_SLOW_WINDOW_HOURS: Final = 2
MERGES_SLOW_WINDOW: Final = timedelta(hours=MERGES_SLOW_WINDOW_HOURS)
MERGES_RATE_WINDOW: Final = timedelta(hours=24)  # slow: under MERGES_SLOW_SHARE of this window's rate
MERGES_SLOW_SHARE: Final = 0.5
QUEUE_LONG_OVER: Final = 20  # more jobs than this waiting for a runner
APPROVED_UNMERGED_AFTER: Final = timedelta(minutes=30)
CLASHES_OVER: Final = 5  # more PRs than this clashing with main
CLASHES_IGNORED: Final = frozenset({883})  # has clashed with main for days; the watchdog leaves it out
WATCHED_RUNNERS: Final = frozenset({"DILSHAN-2", "PRIVATE"})  # the test runners; any other runner isn't checked
RUNNER_OFFLINE_FOR: Final = timedelta(minutes=5)
# The test queue: jobs still waiting for a runner. Running jobs don't count: the office's own role runs are long
# Actions jobs on the same runners, and one slow ticket is not a stopped office.
QUEUED_JOBS: Final = frozenset({"waiting", "blocked"})
RUNNING_JOB: Final = "running"
# How long a problem must last before it is told. Gitea gives no time a runner went offline, so the skill counts
# from the first poll that saw it (the problem's saved `since`).
TELL_AFTER: Final[dict[str, timedelta]] = {"runner_offline": RUNNER_OFFLINE_FOR}

UNKNOWN: Final = object()  # the part a check needs couldn't be read


@dataclass(frozen=True)
class PrFacts:
    number: int
    approved: bool  # labelled ready-to-merge
    mergeable: bool | None  # False = clashes with main; None = Gitea hasn't worked it out yet
    approved_since: datetime | None  # the PR's last update, the closest Gitea gives to when the label went on


@dataclass(frozen=True)
class JobFacts:
    status: str  # Gitea's task status: waiting, running, success, failure, ...
    created_at: datetime
    waiting_since: datetime | None = None  # Gitea's last update of the job: a re-queued job restarts its wait (#1432)
    name: str = ""  # the job's name when it is a plain word (the reader checks), else empty
    labels: frozenset[str] = frozenset()  # a queued job's runs-on labels (#1334); empty: not known


@dataclass(frozen=True)
class RunnerFacts:
    name_id: int  # the runner's id, never its name
    online: bool


@dataclass(frozen=True)
class RunnerLabels:
    """One registered runner's labels and last check-in, from Gitea's database (#1334). Never its name."""

    labels: frozenset[str]
    last_seen: datetime | None  # None: it has never checked in


@dataclass(frozen=True)
class MergedFacts:
    merged_at: datetime
    tickets: frozenset[int]  # the tickets the PR names: #N in its title, Closes/Fixes #N in its body (#1060)


@dataclass(frozen=True)
class OfficeSnapshot:
    """What one poll read. A part that is None couldn't be read, so its checks are UNKNOWN."""

    merged_at: tuple[datetime, ...] | None = None
    open_prs: tuple[PrFacts, ...] | None = None
    jobs: tuple[JobFacts, ...] | None = None
    runners: tuple[RunnerFacts, ...] | None = None
    merged: tuple[MergedFacts, ...] | None = None  # the same merged PRs, with the tickets they name; no check
    # Queued jobs Gitea counts past the page read: they wait too, labels not known. None: the queued list couldn't be
    # read, so the queue is UNKNOWN while the started jobs still serve office_idle (#1334).
    queued_more: int | None = 0
    runner_labels: tuple[RunnerLabels, ...] | None = None  # None: no job can be judged unrunnable (#1334)

    def unreadable(self) -> bool:
        return all(part is None for part in (self.merged_at, self.open_prs, self.jobs, self.runners))


@dataclass(frozen=True)
class Problem:
    id: CheckId
    urgent: bool
    count: int  # the only number the line says
    idle: bool = False  # merges_slow only: nothing merged for MERGES_STOPPED_AFTER, so `count` is minutes (#1060)
    names: tuple[str, ...] = ()  # queue_wait only: the longest-waiting jobs' plain names (#1432)
    unrunnable: int = 0  # queue_long and queue_stuck only: queued jobs left out, as no runner has their labels


Result = Problem | None | object  # object = UNKNOWN
