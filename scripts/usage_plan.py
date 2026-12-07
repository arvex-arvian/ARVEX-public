"""The week usage plan (#1169) as pure functions: where the office should be on the Max week, and what the gap means.

Days run 10:00 to 10:00 Melbourne, the week from Monday 10:00. The totals are the running percent to stay under by
each day's 10:00 end. They already hold the weekday 2% day job (5 x 13 + 16 + 15 + 3 reserve = 99), so the plan's
all-models figure is compared to the line directly and the 2% is never taken off again. No I/O, standard library only.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

MELBOURNE = ZoneInfo("Australia/Melbourne")
TOTALS = (13, 26, 39, 52, 65, 81, 99)
DAY_JOB_PCT = 2  # per weekday, inside the totals
OFFICE_PER_DAY = {"weekday": 11, "Sat": 16, "Sun": 15}
RESERVE_PCT = 3

NORMAL, NO_IDEAS, ESSENTIAL, BOOST, OFF = "normal", "no-ideas", "essential", "boost", "off"
OVER_NO_IDEAS = 3.0  # more than this over the line: no ideas, no research
OVER_ESSENTIAL = 6.0  # more than this over: only HQ, the stall alert, security and earning
UNDER_BOOST = 3.0  # more than this under: pull more work and turn Fable overflow on


def week_start(now: datetime) -> datetime:
    """The last Monday 10:00 Melbourne, as an aware datetime."""
    local = now.astimezone(MELBOURNE)
    day = local.date() - timedelta(days=local.weekday())
    start = datetime(day.year, day.month, day.day, 10, tzinfo=MELBOURNE)
    return start if start <= local else start - timedelta(days=7)


def day_end(start: datetime, index: int) -> datetime:
    """The 10:00 that ends day `index` (0 to 6): wall-clock, so a daylight saving day is 23 or 25 hours long."""
    day = start.date() + timedelta(days=index + 1)
    return datetime(day.year, day.month, day.day, 10, tzinfo=MELBOURNE)


def line_at(now: datetime) -> float:
    """Where the office should be now, in percent. It rises in a straight line over each real day, from the last
    10:00's total to the next one, so the 9pm check isn't always far under the line."""
    start = week_start(now)
    begin = start
    for index, total in enumerate(TOTALS):
        end = day_end(start, index)
        if now < end:
            before = TOTALS[index - 1] if index else 0
            span = (end.astimezone(timezone.utc) - begin.astimezone(timezone.utc)).total_seconds()
            done = (now.astimezone(timezone.utc) - begin.astimezone(timezone.utc)).total_seconds()
            return round(before + (total - before) * done / span, 2)
        begin = end
    return float(TOTALS[-1])


def drift(actual: float, line: float) -> float:
    """Actual minus line, rounded first so exactly +3 is still normal and +3.1 is not."""
    return round(actual - line, 2)


def mode(gap: float | None, source_ok: bool = True) -> str:
    """The scope the office works in. Strict inequalities; no usable figure (or no gap) means off, do nothing."""
    if not source_ok or gap is None:
        return OFF
    if gap > OVER_ESSENTIAL:
        return ESSENTIAL
    if gap > OVER_NO_IDEAS:
        return NO_IDEAS
    if gap < -UNDER_BOOST:
        return BOOST
    return NORMAL
