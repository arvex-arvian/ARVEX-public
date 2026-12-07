"""Spoken times for the Shorts posting slots (`short_slots.py`, #1054): reading "one pm" and saying "1 PM".

Split out of `short_slots.py` (#1753); `short_slots` re-exports `clock` and `parse_time`. The leading underscore
keeps skill discovery from loading this module as a skill.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time

_HOUR_WORDS = ["twelve", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven"]
_NUMBERS = {w: n for n, w in enumerate(_HOUR_WORDS)} | {"twelve": 12}
_MINUTE_WORDS = {"fifteen": 15, "thirty": 30, "forty five": 45, "oh five": 5}


def clock(at: time) -> str:
    """13:00 -> "1 PM", 13:30 -> "1:30 PM", as `youtube_upload.spoken_when` says them."""
    return datetime.combine(date(2000, 1, 1), at).strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")


def parse_time(said: str) -> time | int | None:
    """A spoken time: a `time`, the hour (int, 1-11) when am or pm is missing, or None when it isn't a time.
    "1 pm", "one pm", "13 00" (13:00 after punctuation is dropped), "1 30 pm", "half past one pm", "noon"."""
    t = said.replace("p m", "pm").replace("a m", "am").replace("o clock", "").replace("oclock", "")
    t = " ".join(t.split())
    if t in ("noon", "midday", "12 noon", "twelve noon"):
        return time(12, 0)
    found = re.fullmatch(r"(?:(?P<half>half past) )?(?P<h>\d{1,2}|[a-z]+)(?: (?P<m>\d{2}|fifteen|thirty|forty five"
                         r"|oh five))?(?: ?(?P<ap>am|pm|in the morning|in the afternoon|in the evening|at night))?", t)
    if not found:
        return None
    raw_h, raw_m, ap = found.group("h"), found.group("m"), found.group("ap")
    hour = int(raw_h) if raw_h.isdigit() else _NUMBERS.get(raw_h)
    if hour is None or (found.group("half") and raw_m):
        return None
    minute = 30 if found.group("half") else int(raw_m) if raw_m and raw_m.isdigit() else _MINUTE_WORDS.get(raw_m, 0)
    if minute > 59:
        return None
    if ap:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if ap in ("pm", "in the afternoon", "in the evening", "at night") else 0)
    elif hour == 12 or 13 <= hour <= 23 or (hour == 0 and raw_h.isdigit() and raw_m):
        pass
    elif 1 <= hour <= 11:
        return hour
    else:
        return None
    return time(hour, minute)
