"""The weekly usage pacer (#2289), PR 1: the target line, which readings it trusts, and what HQ and the log show.

The line runs straight to TARGET_PCT at the next Monday 10:00 Melbourne reset, from Dilshan's anchor (a time and a
percent in dilshans-requests/usage/pacer.json) or, with no anchor, from 0% at the last reset. Only a real reading
(the plan's own figure or a screenshot) at most FRESH old counts: with an estimate or a stale one the pacer is off and
says since when. view() gives step 0; the lead round's ladder (office-pc/usage_pacer_ladder.py) sets the real step.
Pure, no I/O.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import usage_plan  # noqa: E402  (the plan week: Monday 10:00 Melbourne)

TARGET_PCT = 98
FRESH = timedelta(hours=2)
REAL = ("plan", "screenshot")
# the guards that hold the ladder's step up (office-pc/usage_pacer_guards.py): the only names the card shows
GUARDS = ("burn guard", "office-paused", "disk watch", "battery guard", "PRIVATE in use", "memory")
# a guard holds the ladder only: the usage watch's boost (the manager's extra slots) doesn't read the guards yet
NOT_THE_BOOST = " (the boost isn't held by it yet)"
# step 2 is meant to open PRIVATE's runners, which can't be reached from DILSHAN yet: it changes nothing (#2289, 2b)
STEP_NOTE = {2: " (PRIVATE not wired)"}
ANCHOR_FILE = "dilshans-requests/usage/pacer.json"  # {"anchor": {"at": "<ISO time with zone>", "pct": 18}}


def next_reset(now: datetime) -> datetime:
    """The Monday 10:00 Melbourne that ends this plan week (wall-clock, so a daylight saving week is 167 or 169 h)."""
    return usage_plan.day_end(usage_plan.week_start(now), 6)


def _when(value: object) -> datetime | None:
    """An ISO time with a zone as an aware datetime, else None (a naive or odd value is not trusted)."""
    try:
        when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else None


def _number(value: object) -> float | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    try:
        return float(value)
    except OverflowError:  # an integer too big for a float
        return None


def anchor_of(data: object, now: datetime) -> tuple[datetime, float] | None:
    """The anchor from pacer.json's parsed content, or None when it is missing, malformed or not in this week."""
    anchor = data.get("anchor") if isinstance(data, dict) else None
    if not isinstance(anchor, dict):
        return None
    at, pct = _when(anchor.get("at")), _number(anchor.get("pct"))
    if at is None or pct is None or not 0 <= pct < TARGET_PCT:
        return None
    if not usage_plan.week_start(now) <= at < next_reset(now):
        return None
    return at, pct


def _between(now: datetime, begin: tuple[datetime, float], end: tuple[datetime, float]) -> float:
    """The straight line from `begin` to `end`, in UTC seconds so a daylight saving change doesn't bend it."""
    span = (end[0].astimezone(timezone.utc) - begin[0].astimezone(timezone.utc)).total_seconds()
    done = (now.astimezone(timezone.utc) - begin[0].astimezone(timezone.utc)).total_seconds()
    return round(begin[1] + (end[1] - begin[1]) * min(1.0, max(0.0, done / span)), 2)


def target_at(now: datetime, anchor: tuple[datetime, float] | None = None) -> float:
    """Where usage should be now, in percent. Before the anchor's time the line runs from 0% at the reset to it."""
    start, end = (usage_plan.week_start(now), 0.0), (next_reset(now), float(TARGET_PCT))
    if anchor is None:
        return _between(now, start, end)
    return _between(now, anchor, end) if now >= anchor[0] else _between(now, start, anchor)


def stamp(when: datetime) -> str:
    """Melbourne time, short: "01 Dec 14:11"."""
    return f"{when.astimezone(usage_plan.MELBOURNE):%d %b %H:%M}"


def usable(reading: dict | None, now: datetime) -> tuple[bool, str]:
    """Whether the pacer may act on `reading` (hq_data_usage.pool_reading's all-models pick), and if not, why."""
    if not isinstance(reading, dict) or reading.get("source") not in REAL:
        return False, "pacer off: no real reading this week"
    at, pct = _when(reading.get("read_at")), _number(reading.get("pct"))
    if at is None or pct is None or not 0 <= pct <= 100 or at > now:
        return False, "pacer off: the real reading has no usable time or percent"
    if now - at > FRESH:
        return False, f"pacer off: no real reading since {stamp(at)}"
    reset = _when(reading.get("reset_at"))
    if reset is not None and reset <= now:
        return False, f"pacer off: no real reading since the reset at {stamp(reset)}"
    return True, ""


def view(now: datetime, reading: dict | None, anchor: tuple[datetime, float] | None) -> dict:
    """What HQ's usage card and the round log show. Gap = reading - target, negative means behind (as usage_plan)."""
    on, note = usable(reading, now)
    target = target_at(now, anchor)
    pct = round(float(reading["pct"]), 1) if on and reading else None
    real = isinstance(reading, dict) and reading.get("source") in REAL
    return {"on": on, "reading_pct": pct, "target_pct": round(target, 1),
            "gap": round(pct - target, 1) if pct is not None else None,
            # the boost's own number (usage_watch_rules: 2 decimals), which the ladder steps on
            "drift": usage_plan.drift(float(reading["pct"]), target) if pct is not None else None,
            "source": reading.get("source") if real else None,
            "read_at": reading.get("read_at") if real else None,
            "reset_at": next_reset(now).isoformat(timespec="minutes"), "end_pct": TARGET_PCT,
            "anchor": {"at": anchor[0].isoformat(timespec="minutes"), "pct": anchor[1]} if anchor else None,
            "step": 0, "note": note}


def log_line(v: dict) -> str:
    """One line for the lead round log: numbers and a fixed guard name only, never a token or ticket text."""
    if not v["on"]:
        return f"usage pacer: {v['note']}; target {v['target_pct']:.1f} step {v['step']}"
    read = _when(v["read_at"])
    when = f"{read.astimezone(usage_plan.MELBOURNE):%H:%M}" if read else "?"
    later = STEP_NOTE.get(v["step"], "")
    held = f"; held by {v['held_by']}{NOT_THE_BOOST}" if v.get("held_by") else ""
    return (f"usage pacer: reading {v['reading_pct']:.1f} ({v['source']} {when}) target {v['target_pct']:.1f} "
            f"gap {v['gap']:+.1f} step {v['step']}{later}{held}")
