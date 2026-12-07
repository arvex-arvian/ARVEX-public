"""The self-check's push text (#1246), split out of `self_checks` (#1709), which re-exports it."""

from __future__ import annotations

from collections.abc import Iterable

from .office_checks import Problem
from .self_checks_base import (
    BACKUP,
    CLASH_PILE,
    CLASH_PILE_OVER,
    CLASH_STUCK_AFTER,
    COPY,
    HELPER,
    HELPER_DOWN,
    MAX_NAMES,
    NO_CI_AFTER,
    RELEASE,
    _hours,
)
from .self_checks_uploads import UPLOAD_WINDOW, UPLOADS

# -- the push

def _names(ids: Iterable[str]) -> str:
    names = sorted(cid.split(":", 1)[1] for cid in ids)
    shown = ", ".join(names[:MAX_NAMES])
    return f"{shown} and {len(names) - MAX_NAMES} more" if len(names) > MAX_NAMES else shown


def _of(ids: Iterable[str], kind: str) -> list[str]:
    return [cid for cid in ids if cid.startswith(kind)]


def self_text(problems: list[Problem], recovered: list[str]) -> str:
    """One push for a self-check: what is wrong, then what cleared. Each kind is one line, however many it names."""
    ids = [p.id for p in problems]
    lines = []
    if found := _of(ids, "workflow_disabled:"):
        lines.append(f"Office workflows switched off: {_names(found)}.")
    if found := _of(ids, "timer_late:"):
        lines.append(f"Office timers have stopped running: {_names(found)}.")
    if found := _of(ids, "pr_no_ci:"):
        lines.append(f"No CI on the newest commit for over {_hours(NO_CI_AFTER)} hours, PRs: {_names(found)}.")
    for p in problems:
        if p.id == RELEASE:
            age = f"{p.count // 24} days" if p.count >= 48 else f"{p.count} hours"  # from when it became due (#2212)
            lines.append(f"The weekly release has been due for {age} and hasn't come.")
        if p.id == HELPER_DOWN:
            lines.append(f"The merge helper has stopped: no loop for {p.count} minutes. Nothing restarts it.")
        if p.id == HELPER:
            lines.append(f"The merge helper's log has gone quiet with {p.count} green approved "
                         f"{'PR' if p.count == 1 else 'PRs'} waiting: is merge_watch still running?")
    for p in problems:
        if p.id.startswith(f"{BACKUP}:"):
            lines.append(f"The backup on {p.id.split(':', 1)[1]} failed {p.count} office "
                         f"{'job' if p.count == 1 else 'jobs'}: rerun {'it' if p.count == 1 else 'them'}.")
        if p.id == CLASH_PILE:
            lines.append(f"{p.count} PRs clash with main, more than {CLASH_PILE_OVER}: the merge queue can't keep up.")
    if found := _of(ids, "clash_stuck:"):
        lines.append(f"A clash with main has had no conflict fixer run for over {_hours(CLASH_STUCK_AFTER)} hours, "
                     f"PRs: {_names(found)}.")
    for p in problems:
        if p.id == COPY:
            lines.append(f"ARVEX on Dilshan's PC is {p.count} commits behind main.")
        if p.id == UPLOADS:
            lines.append(f"{p.count} office {'run' if p.count == 1 else 'runs'} in the last "
                         f"{_hours(UPLOAD_WINDOW)} hours saved no cost artifact: the budget reads low.")
    if found := _of(recovered, "workflow_disabled:"):
        lines.append(f"Back to normal: switched on again: {_names(found)}.")
    if found := _of(recovered, "timer_late:"):
        lines.append(f"Back to normal: timers running again: {_names(found)}.")
    if found := _of(recovered, "pr_no_ci:"):
        lines.append(f"Back to normal: CI has run, or the PR closed: {_names(found)}.")
    if CLASH_PILE in recovered:
        lines.append(f"Back to normal: {CLASH_PILE_OVER} or fewer PRs clash with main.")
    if found := _of(recovered, "clash_stuck:"):
        lines.append(f"Back to normal: the conflict fixer has run, or the clash is gone: {_names(found)}.")
    if COPY in recovered:
        lines.append("Back to normal: ARVEX on Dilshan's PC has caught up.")
    if UPLOADS in recovered:
        lines.append("Back to normal: no office run in the last day is missing its cost artifact.")
    if RELEASE in recovered:
        lines.append("Back to normal: the release is out.")
    if HELPER_DOWN in recovered:
        lines.append("Back to normal: the merge helper is running again.")
    if HELPER in recovered:
        lines.append("Back to normal: the merge helper is logging again, or no PR is ready for it.")
    if _of(recovered, f"{BACKUP}:"):
        lines.append("Back to normal: the last backup failed no office jobs.")
    return " ".join(lines)
