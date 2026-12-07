"""Today's reply speed against recent days, from the turns in the log (#788).

Moved out of `reply_speed.py` (#1752); `from arvex.skills.reply_speed import X` still works for every name here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from .reply_speed_log import Turn

RECENT_DAYS = 7  # today is compared with up to this many days before it
CARD_DAYS = 7  # rows on the card, today included
MIN_TURNS = 3  # fewer voice turns today than this and today has no average yet
SLOW_RATIO = 1.25  # today this much slower than recent days...
SLOW_SECONDS = 0.3  # ...and at least this many seconds slower is a slow day; the mirror of both is a quick one


def _mean(values: list[float]) -> float:
    return sum(values) / len(values)


def slowest(turns: list[Turn]) -> str:
    """The slowest step on average over `turns` (not empty): stt, brain, voice, or both (no reply times)."""
    split = [t for t in turns if t.reply is not None]
    if not split:
        stt = _mean([t.text for t in turns])
        both = _mean([max(t.voice - t.text, 0.0) for t in turns])
        return "stt" if stt > both else "both"
    stt, brain, voice = [], [], []
    for t in split:
        reply = t.reply or 0.0
        stt.append(t.text)
        brain.append(max(reply - t.text, 0.0))
        voice.append(max(t.voice - reply, 0.0))
    steps = {"stt": _mean(stt), "brain": _mean(brain), "voice": _mean(voice)}
    return max(steps, key=lambda k: steps[k])


@dataclass(frozen=True)
class Report:
    today: float | None  # today's average time to the first word; None with fewer than MIN_TURNS turns
    today_turns: int
    recent: float | None  # the average over the RECENT_DAYS before today; None if none of them had a turn
    span: int  # how many days back the recent average reaches (1..RECENT_DAYS); 0 without one
    step: str | None  # the slowest step: today's when today has an average, else the recent days'
    trend: str  # "slow", "quick", "same", or "" when there is nothing to compare
    days: list[tuple[date, float]]  # (day, average) for the card, oldest first, only days with turns
    any_turns: bool


def build(turns: list[Turn], today: date) -> Report:
    by_day: dict[date, list[Turn]] = {}
    for t in turns:
        by_day.setdefault(t.day, []).append(t)
    todays = by_day.get(today, [])
    earlier = [t for t in turns if today - timedelta(days=RECENT_DAYS) <= t.day < today]
    today_avg = _mean([t.voice for t in todays]) if len(todays) >= MIN_TURNS else None
    recent = _mean([t.voice for t in earlier]) if earlier else None
    span = (today - min(t.day for t in earlier)).days if earlier else 0
    step = slowest(todays) if today_avg is not None else (slowest(earlier) if earlier else None)
    trend = ""
    if today_avg is not None and recent is not None:
        if today_avg >= recent * SLOW_RATIO and today_avg - recent >= SLOW_SECONDS:
            trend = "slow"
        elif today_avg <= recent * (2 - SLOW_RATIO) and recent - today_avg >= SLOW_SECONDS:
            trend = "quick"
        else:
            trend = "same"
    days = []
    for offset in range(CARD_DAYS - 1, -1, -1):
        day = today - timedelta(days=offset)
        got = by_day.get(day, [])
        if got and (day != today or today_avg is not None):
            days.append((day, _mean([t.voice for t in got])))
    return Report(today_avg, len(todays), recent, span, step, trend, days, bool(turns))
