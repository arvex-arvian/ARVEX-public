"""The keep-warm alarm checks and what ARVEX says about the laptops (#1121).

Split out of `rc_warm.py` (#1765), which re-exports every name here.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from typing import Final

from .office_checks import UNKNOWN, Problem, Result
from .rc_warm_beat import (
    DOWN,
    FAILS_TO_TELL,
    FUTURE_SLACK,
    GONE,
    LAPTOPS,
    RC_FAILED,
    RC_PARKED,
    RC_STALE,
    STALE_AFTER,
    Beat,
)

# -- the alarm

class _RcIds:
    """The ids the alarm's saved state may hold."""

    def __contains__(self, cid: object) -> bool:
        if not isinstance(cid, str):
            return False
        kind, _, laptop = cid.partition(":")
        return kind in (RC_FAILED, RC_STALE, RC_PARKED) and laptop in LAPTOPS


RC_IDS: Final = _RcIds()


def _minutes(delta: timedelta) -> int:
    return max(0, int(delta.total_seconds() // 60))


def rc_results(beat: Beat | None, now: datetime, enabled: bool) -> dict[str, Result]:
    """The three checks for this laptop's own beat. No beat: nothing can be told (the caller says `rc unknown`).
    A session that is gone is urgent (`rc_failed`); one that runs but couldn't be refreshed is not (`rc_parked`)."""
    if beat is None:
        return {}
    failed, stale, parked = f"{RC_FAILED}:{beat.laptop}", f"{RC_STALE}:{beat.laptop}", f"{RC_PARKED}:{beat.laptop}"
    if not enabled:
        return {failed: None, stale: None, parked: None}
    if now - beat.at >= STALE_AFTER:
        return {failed: UNKNOWN, stale: Problem(stale, False, _minutes(now - beat.at)), parked: UNKNOWN}
    told = beat.fails >= FAILS_TO_TELL
    return {failed: Problem(failed, True, beat.fails) if told and beat.status in GONE else None, stale: None,
            parked: Problem(parked, False, beat.fails) if told and beat.status == "parked" else None}


def rc_text(problems: list[Problem], recovered: list[str]) -> str:
    """One push in fixed words: a laptop name and a number, nothing else."""
    lines = []
    for p in problems:
        laptop = p.id.split(":", 1)[1]
        if p.id.startswith(RC_FAILED):
            lines.append(f"{laptop}'s Remote Control session couldn't be restarted ({p.count} tries). "
                         f"Run claude remote-control on {laptop} by hand.")
        elif p.id.startswith(RC_PARKED):
            lines.append(f"{laptop}'s Remote Control session is idle and couldn't be refreshed ({p.count} tries). "
                         f"Restart it on {laptop} by hand.")
        else:
            lines.append(f"{laptop}'s keep-warm check hasn't run for {p.count} minutes.")
    for cid in recovered:
        laptop = cid.split(":", 1)[1]
        if cid.startswith(RC_FAILED):
            lines.append(f"Back to normal: {laptop}'s Remote Control session is running again.")
        elif cid.startswith(RC_PARKED):
            lines.append(f"Back to normal: {laptop}'s Remote Control session isn't stuck idle any more.")
        else:
            lines.append(f"Back to normal: {laptop}'s keep-warm check is running again.")
    return " ".join(lines)


# -- what ARVEX says

def _ago(delta: timedelta) -> str:
    minutes = _minutes(delta)
    if minutes == 0:
        return "just now"
    return f"{minutes} minute{'s' if minutes != 1 else ''} ago"


def say_one(laptop: str, beat: Beat | None, now: datetime) -> str:
    if beat is None or now - beat.at >= STALE_AFTER or beat.at - now >= FUTURE_SLACK:
        return f"I can't tell if {laptop} is ready."
    if beat.status == "alive":
        return f"{laptop} is ready."
    if beat.status == "off":
        return f"{laptop} isn't being kept warm."
    if beat.status == "parked":
        if beat.fails >= FAILS_TO_TELL:
            return f"{laptop} is not answering and couldn't be refreshed. The office alarm pushes you about it."
        return f"{laptop} is not answering, refreshing."
    if beat.status in DOWN and beat.fails >= FAILS_TO_TELL:
        return f"{laptop} couldn't be restarted. The office alarm pushes you about it."
    return f"{laptop} dropped {_ago(now - beat.since)}, restarting."


def say_ready(beats: Mapping[str, Beat], now: datetime, laptops: Iterable[str] = LAPTOPS) -> str:
    return " ".join(say_one(laptop, beats.get(laptop), now) for laptop in laptops)
