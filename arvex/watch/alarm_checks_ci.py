"""The office alarm's CI and review-desk checks (#1152): pure, like the rest of `alarm_checks`.

`main_red`: the newest finished CI run on main failed, and main has stayed red for MAIN_RED_AFTER (#1154: on 2 Nov
a red test on main blocked every merge and nobody noticed). Pushes and the nightly run (the only one that runs the
tests since #2290) are judged apart: a green run, or a green re-run of the red one, of the same kind clears it.

`reviews_paused`: for REVIEWS_PAUSED_AFTER every review-desk run did no review, PRs wait for one, and the office isn't
really paused (#1173: a missing office-paused label made every desk run say "paused" for hours). An office-paused
issue or autopilot off is told by its own check, so this one stays quiet then. A skip in quiet hours ends the streak
before the check (scripts/office_alarm_ci.py): a skip then is on purpose.

Neither is urgent. A part that couldn't be read is UNKNOWN, never "all fine". Lines are fixed words and one number.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Final

from .office_checks import UNKNOWN, Problem, Result

if TYPE_CHECKING:
    from .alarm_checks_base import AlarmSnapshot

MAIN_RED_AFTER: Final = timedelta(minutes=30)
REVIEWS_PAUSED_AFTER: Final = timedelta(minutes=60)
CI_IDS: Final = ("main_red", "reviews_paused")


@dataclass(frozen=True)
class MainCi:
    """CI on main as one run read it. `red_since`: when the oldest failed run of the current red streak finished,
    or None when the newest finished run is green."""

    red_since: datetime | None


@dataclass(frozen=True)
class ReviewRun:
    """One review-desk run: when it started, whether a review job ran (None: its jobs couldn't be judged) and when
    its scope job decided (None: not known)."""

    started: datetime
    reviewed: bool | None
    decided: datetime | None = None


def _minutes(delta: timedelta) -> int:
    return max(0, int(delta.total_seconds() // 60))


def main_red(s: AlarmSnapshot, now: datetime) -> Result:
    if s.main_ci is None:
        return UNKNOWN
    since = s.main_ci.red_since
    if since is None:
        return None
    return Problem("main_red", False, _minutes(now - since)) if now - since >= MAIN_RED_AFTER else None


def reviews_paused(s: AlarmSnapshot, now: datetime) -> Result:
    """The number is the minutes since the first run of the streak that did no review."""
    if s.paused or s.autopilot is False:
        return None  # really paused: office_paused or autopilot_off tells it
    if s.paused is None or s.autopilot is None or s.review_runs is None or s.prs_waiting is None:
        return UNKNOWN
    if s.prs_waiting <= 0:
        return None
    first: datetime | None = None
    for run in sorted(s.review_runs, key=lambda r: r.started, reverse=True):  # newest first
        if run.reviewed is None:
            return UNKNOWN
        if run.reviewed:
            break
        first = run.started
    if first is None or now - first < REVIEWS_PAUSED_AFTER:
        return None
    return Problem("reviews_paused", False, _minutes(now - first))


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def ci_line(p: Problem) -> str:
    n = max(0, p.count)
    if p.id == "main_red":
        return f"CI on main has been red for {_plural(n, 'minute')}."
    return f"The review desk has reviewed nothing for {_plural(n, 'minute')} while PRs wait."


CI_BACK: Final = {
    "main_red": "CI on main is green.",
    "reviews_paused": "the review desk is reviewing again.",
}
