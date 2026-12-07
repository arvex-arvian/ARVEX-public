"""The autopilot routine's jobs, their saved state and their result lines (#973).

Moved out of `routine.py` (#1735); `from arvex.autopilot.routine import RoutineJob` still works.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from .schedule import Schedule

MAX_FAILURES = 3  # failures in a row that pause a job
RESULT_CHARS = 120  # a result line is cut to this length

# Hold reasons, said as "It's on, but waiting while {reason}."
TOOLS_PAUSED = "tools are paused"
MEETING = "meeting notes run"

# How a job ended, as the routine sees it
OK, FAILED, CANCELLED, NOT_BUILT = "ok", "failed", "cancelled", "not built"
NOT_BUILT_LINE = "not built yet"  # the result line of a job that raised NotBuiltYet starts with this

# What run_now() returns, besides a hold reason and NOT_BUILT
STARTED, ALREADY_RUNNING, BUSY, NO_BUDGET, NOT_READY, UNKNOWN = (
    "started", "already running", "busy", "budget", "not ready", "unknown")

_SPOKEN = {"gig_check": "the gig check", "email_check": "the email check", "sales_check": "the sales check",
           "niche_scan": "the niche scan", "short": "the Short", "character_short": "the character videos",
           "weekly_shorts": "the weekly Shorts", "apify_check": "the Apify check",
           "nova_long_cut": "the Sunday Short", "daily_short_1": "the first daily Short",
           "daily_short_2": "the second daily Short",
           "platform_check": "the platform check"}


class NotBuiltYet(Exception):
    """Raised by a job whose underlying piece hasn't landed yet. Skipped quietly, never a failure."""


@dataclass(frozen=True)
class RoutineJob:
    key: str  # "gig_check"; also the key in state.json
    schedule: Schedule
    run: Callable[[], Awaitable[object]] | None = None  # None: the piece isn't built yet
    announce: bool = False  # True: a scheduled run that worked also sends its result as one note

    @property
    def spoken(self) -> str:
        return spoken_name(self.key)

    @property
    def label(self) -> str:
        """The jobs.py label: "autopilot gig check", so "cancel the gig check" still finds it."""
        return "autopilot " + self.spoken.removeprefix("the ")


def spoken_name(key: str) -> str:
    return _SPOKEN.get(key) or "the " + " ".join(key.replace("_", " ").split())


def paused_note(job: RoutineJob) -> str:
    """The one note when a job is paused. The spoken name only: never error text or private details."""
    name = job.spoken[:1].upper() + job.spoken[1:]
    return f"{name} failed three times in a row, so I've paused it. Say start the autopilot to try again."


@dataclass
class JobState:
    last_slot: datetime | None = None  # the newest slot handled: run, skipped or not built
    last_run: datetime | None = None  # when it last started for real
    failures: int = 0  # in a row
    last_result: str | None = None  # "2 reply drafts", "not built yet", "failed"


class JobRunner(Protocol):
    """What the routine needs of `arvex.jobs.JobManager`."""

    def start_task(self, label: str, func: Callable[[], Awaitable[object]]) -> str: ...

    def get(self, job_id: str) -> Any: ...


def may_run(key: str) -> bool:
    """The budget hook: may this job run now? Always yes for now; #977 and #962 fill it in."""
    return True


def result_line(value: object) -> str:
    """A job's return value as one short line ("2 reply drafts"). Anything that isn't text is "done"."""
    text = " ".join(value.split()) if isinstance(value, str) else ""
    return text[:RESULT_CHARS] or "done"


def not_built_line(exc: NotBuiltYet) -> str:
    """"not built yet", or "not built yet: Gumroad isn't connected" when the job said why."""
    why = " ".join(str(exc).split())[:RESULT_CHARS]
    return f"{NOT_BUILT_LINE}: {why}" if why else NOT_BUILT_LINE


def done_note(job: RoutineJob, line: str) -> str:
    """The note after a run by hand, or a scheduled run of a job that announces: "The email check: 2 reply drafts." """
    name = job.spoken[:1].upper() + job.spoken[1:]
    return f"{name}: {line.rstrip('.')}."


def _iso(at: datetime | None) -> str | None:
    return at.isoformat(timespec="seconds") if at is not None else None


def _time(raw: object) -> datetime | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise TypeError("not a time")
    return datetime.fromisoformat(raw).replace(tzinfo=None)
