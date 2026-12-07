"""The autopilot jobs' schedules and how many Shorts and character videos a week (#974).

Moved out of `jobs.py` (#1735); `from arvex.autopilot.jobs import shorts_per_week` still works.
"""

from __future__ import annotations

import logging
from datetime import time

from .schedule import FRI, MON, SAT, SUN, THU, TUE, WED, Daily, Monthly, Weekly

log = logging.getLogger(__name__)

SHORTS_PER_WEEK, SHORTS_MIN, SHORTS_MAX = 3, 3, 5
SHORT_DAYS = {3: (MON, WED, FRI), 4: (MON, TUE, THU, SAT), 5: (MON, TUE, WED, THU, FRI)}
CHARACTER_VIDEOS, CHARACTER_MIN, CHARACTER_MAX = 4, 3, 5
CHARACTER_SCHEDULE = Weekly((SAT,), time(9, 0))  # the AI character's batch, once a week (#933)
WEEKLY_SHORTS_KEY = "weekly_shorts"
WEEKLY_SHORTS_SCHEDULE = Weekly((MON, TUE, WED), time(7, 0))  # Monday makes what fits; Tue, Wed finish (#1113)
BYTE_HAS_TWO = "Byte already has this week's two Shorts, so I made no more."
APIFY_SCHEDULE = Monthly(1, time(9, 0))  # last month's Apify earnings, on the 1st (#1073)
SUNDAY_CUT_SCHEDULE = Weekly((SUN,), time(9, 0))  # the Short cut from the week's long video (#1115)
PLATFORM_SCHEDULE = Daily(time(7, 15))  # the round-3 platforms' check (#1090)
PLATFORM_REF = "platform-drafts:"  # no skill claims it, so a yes only approves the item: nothing is sent
# Daily Shorts (#1850): two runs a day, each making the next missing Short, well within RUN_TIMEOUT each
DAILY_SHORT_JOBS = (("daily_short_1", Daily(time(7, 30))), ("daily_short_2", Daily(time(8, 30))))


def _clamped(raw: str, setting: str, default: int, lo: int, hi: int) -> int:
    raw = raw.strip()
    if not raw:
        return default
    try:
        n = int(raw)
    except ValueError:
        log.warning("%s must be a whole number; using %d.", setting, default)
        return default
    clamped = min(max(n, lo), hi)
    if clamped != n:
        log.warning("%s is %d to %d; using %d.", setting, lo, hi, clamped)
    return clamped


def shorts_per_week(raw: str) -> int:
    """`ARVEX_AUTOPILOT_SHORTS_PER_WEEK`: 3 to 5, default 3. Out of range is clamped, not a number is the
    default, each with one log line."""
    return _clamped(raw, "ARVEX_AUTOPILOT_SHORTS_PER_WEEK", SHORTS_PER_WEEK, SHORTS_MIN, SHORTS_MAX)


def character_per_week(raw: str) -> int:
    """`ARVEX_CHARACTER_VIDEOS_PER_WEEK`: 3 to 5, default 4, clamped like `shorts_per_week`."""
    return _clamped(raw, "ARVEX_CHARACTER_VIDEOS_PER_WEEK", CHARACTER_VIDEOS, CHARACTER_MIN, CHARACTER_MAX)
