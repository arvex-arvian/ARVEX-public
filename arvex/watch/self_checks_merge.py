"""The self-check's merge helper and clash checks (#1301, #1476), split out of `self_checks` (#1709)."""

from __future__ import annotations

from datetime import datetime

from .office_checks import CLASHES_IGNORED, UNKNOWN, Problem, Result
from .self_checks_base import (
    CLASH_PILE,
    CLASH_PILE_OVER,
    CLASH_STUCK_AFTER,
    FIXER,
    HELPER,
    HELPER_DOWN,
    HELPER_DOWN_AFTER,
    HELPER_QUIET_AFTER,
    SelfSnapshot,
    _forget,
    _hours,
    _minutes,
)


def _helper_down(s: SelfSnapshot, now: datetime) -> Result:
    """The helper's loop has stopped. The number is the minutes since it last went round."""
    if s.helper_beat_at is None:
        return UNKNOWN
    age = now - s.helper_beat_at
    return Problem(HELPER_DOWN, True, _minutes(age)) if age >= HELPER_DOWN_AFTER else None


def _helper(s: SelfSnapshot, now: datetime) -> Result:
    """The helper is quiet with work it could do. A PR still on CI, red, stacked on another PR, or only just ready
    after a quiet night says nothing about the helper, so only a PR that has sat ready counts. The number is how many
    PRs wait. A PR whose CI couldn't be read might be one of them, so with none found that is UNKNOWN."""
    if s.helper_log_at is None:
        return UNKNOWN
    if now - s.helper_log_at < HELPER_QUIET_AFTER:
        return None
    if s.prs is None:
        return UNKNOWN
    waiting = sum(1 for p in s.prs if p.merge_ready_at is not None and now - p.merge_ready_at >= HELPER_QUIET_AFTER)
    if waiting:
        return Problem(HELPER, True, waiting)
    return UNKNOWN if any(p.has_ci is None for p in s.prs) else None


def _clashes(s: SelfSnapshot, now: datetime, results: dict[str, Result]) -> None:
    """The pile (urgent: the queue can't keep up) and each PR whose clash nobody has tried to fix for 2 hours. The
    fixer works across every clashing PR, so any run of it since the label went on counts as a try."""
    if s.prs is None:
        results[CLASH_PILE] = UNKNOWN
        _forget(results, "clash_stuck:")
        return
    clashing = [p for p in s.prs if p.clash and p.number not in CLASHES_IGNORED]
    results[CLASH_PILE] = Problem(CLASH_PILE, True, len(clashing)) if len(clashing) > CLASH_PILE_OVER else None
    fixer_known = s.last_run is not None and FIXER in s.last_run
    fixed_at = s.last_run.get(FIXER) if s.last_run is not None else None
    for pr in s.prs:
        cid = f"clash_stuck:{pr.number}"
        if not pr.clash or pr.number in CLASHES_IGNORED:
            results[cid] = None
        elif pr.clash_since is None or not fixer_known:
            results[cid] = UNKNOWN
        elif now - pr.clash_since < CLASH_STUCK_AFTER or (fixed_at is not None and fixed_at >= pr.clash_since):
            results[cid] = None
        else:
            results[cid] = Problem(cid, False, _hours(now - pr.clash_since))
