"""PASS or FAIL for one office piece after a reboot (#1519). Pure: no I/O, so the tests use fake `Seen` data.

A probe that couldn't be read is None (or not in `Seen` at all) and makes the piece unknown, which prints
`FAIL <piece> unknown`: never PASS, the same rule as arvex/watch/office_checks.py. A known failure wins over an
unknown one, because it says more. Reasons are fixed words only, never output, command lines or log text.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from boot_pieces import (
    DOCKER,
    FILE_FRESH,
    HTTP,
    PROCESS,
    SERVICE,
    STALE_AFTER,
    TASK_RAN,
    TASK_RUNNING,
    Piece,
    Probe,
)

MISSING = "missing"  # the service, task or file isn't there at all (read fine: that is a FAIL, not unknown)
TASK_OK = 0
TASK_STILL_RUNNING = 0x41301  # SCHED_S_TASK_RUNNING: the run that started after the boot hasn't ended yet

NOT_RUNNING, NOT_RUN, RUN_FAILED = "not running", "not run since boot", "last run failed"
STALE, NO_ANSWER, UNKNOWN, NOT_INSTALLED = "stale", "no answer", "unknown", "not installed"


@dataclass(frozen=True)
class TaskSeen:
    """What Get-ScheduledTask and Get-ScheduledTaskInfo said about one task."""

    state: str  # "Running", "Ready", "Disabled", ...
    last_run: datetime | None  # None: never ran
    last_result: int | None


@dataclass(frozen=True)
class Verdict:
    ok: bool | None  # None: couldn't tell, printed as FAIL ... unknown
    reason: str = ""


Seen = Mapping[Probe, object]  # what each probe read; None or absent: couldn't be read


def _task(seen: object, boot_at: datetime, running: bool) -> str | None:
    if not isinstance(seen, TaskSeen):
        return UNKNOWN
    if running:
        return None if seen.state == "Running" else NOT_RUNNING
    if seen.last_run is None or seen.last_run <= boot_at:
        return NOT_RUN
    if seen.state == "Running" or seen.last_result in (TASK_OK, TASK_STILL_RUNNING):
        return None
    return RUN_FAILED


def _fresh(seen: object, path: str, boot_at: datetime, now: datetime) -> str | None:
    if not isinstance(seen, datetime) or path not in STALE_AFTER:
        return UNKNOWN
    return None if seen > boot_at and now - seen <= STALE_AFTER[path] else STALE


def _probe(kind: str, target: str, seen: object, boot_at: datetime, now: datetime) -> str | None:
    """None when the probe passes, else its fixed reason."""
    if seen is None:
        return UNKNOWN
    if seen == MISSING:
        return MISSING
    if kind == SERVICE:
        return None if seen == "Running" else NOT_RUNNING if isinstance(seen, str) else UNKNOWN
    if kind in (TASK_RUNNING, TASK_RAN):
        return _task(seen, boot_at, kind == TASK_RUNNING)
    if kind == FILE_FRESH:
        return _fresh(seen, target, boot_at, now)
    if not isinstance(seen, (bool, int)):
        return UNKNOWN
    if kind == HTTP:
        return None if seen == 200 else NO_ANSWER
    if kind == PROCESS:
        return None if seen is True else NOT_RUNNING
    if kind == DOCKER:
        return None if seen is True else NO_ANSWER
    return UNKNOWN


def judge(piece: Piece, seen: Seen, boot_at: datetime, now: datetime) -> Verdict:
    """The verdict for one piece from every probe it has."""
    if piece.optional and seen.get((piece.kind, piece.target)) == MISSING:
        return Verdict(True, NOT_INSTALLED)
    reasons = [_probe(kind, target, seen.get((kind, target)), boot_at, now) for kind, target in piece.probes]
    known = [r for r in reasons if r not in (None, UNKNOWN)]
    if known:
        return Verdict(False, known[0])
    if UNKNOWN in reasons:
        return Verdict(None, UNKNOWN)
    return Verdict(True)


def line(piece: Piece, verdict: Verdict) -> str:
    """`PASS gitea`, `PASS rc-session (not installed)`, `FAIL docker no answer` or `FAIL hq-refresh unknown`."""
    if verdict.ok is True:
        return f"PASS {piece.key}" + (f" ({verdict.reason})" if verdict.reason else "")
    return f"FAIL {piece.key} {verdict.reason or UNKNOWN}"
