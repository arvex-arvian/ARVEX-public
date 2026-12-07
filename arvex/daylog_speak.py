# Daily log answers: days and times the way a person says them, the gist of a turn, and the spoken results.
# Part of arvex/daylog.py (#1728).

from __future__ import annotations

import datetime as dt
import re

from .daylog_base import (
    GIST_CHARS,
    MAX_KEEP_DAYS,
    MIN_KEEP_DAYS,
    READ_RESULTS,
    SAID_DAYLOG_FEW,
    SAID_DAYLOG_MANY,
    SAID_DAYLOG_MANY_PHONE,
    SAID_DAYLOG_NOTHING_BOTH,
    SAID_DAYLOG_NOTHING_DAY,
    SAID_DAYLOG_NOTHING_TOPIC,
    SAID_DAYLOG_ONE,
    LogEntry,
    Search,
)

_STAMP = re.compile(r"^\[[^\]]*\]\s*")
_URL = re.compile(r"\b(?:https?://|www\.)\S+", re.IGNORECASE)
_CODE = re.compile(r"```.*?```|`[^`]*`", re.DOTALL)
_QUOTES = re.compile(r"[\"“”‘’]")


def _ordinal(n: int) -> str:
    suffix = "th" if 11 <= n % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def spoken_day(day: dt.date, today: dt.date) -> str:
    """"today", "yesterday", "Monday" within the last 6 days, else "the 3rd of November".

    Never "03"; the year only when it isn't this one."""
    back = (today - day).days
    if back == 0:
        return "today"
    if back == 1:
        return "yesterday"
    if 1 < back <= 6:
        return day.strftime("%A")
    text = f"the {_ordinal(day.day)} of {day.strftime('%B')}"
    return text if day.year == today.year else f"{text} {day.year}"


def spoken_on(day: dt.date, today: dt.date) -> str:
    """The day with "on" where a person says it: "yesterday", "on Monday", "on the 3rd of November"."""
    said = spoken_day(day, today)
    return said if said in ("today", "yesterday") else f"on {said}"


def spoken_time(at: dt.datetime) -> str:
    """"4 pm", "9:30 am": never 24-hour, never ":00"."""
    hour = at.hour % 12 or 12
    half = "am" if at.hour < 12 else "pm"
    return f"{hour} {half}" if at.minute == 0 else f"{hour}:{at.minute:02d} {half}"


def gist(text: str) -> str:
    """About GIST_CHARS of the owner's words, cut at a word, without the date stamp, quotes, links or code."""
    text = _STAMP.sub("", text, count=1)
    text = _CODE.sub(" ", text)
    text = _URL.sub(" ", text)
    text = _QUOTES.sub("", text)
    text = " ".join(text.split()).rstrip(" .!?,;:")
    if len(text) <= GIST_CHARS:
        return text
    cut = text[:GIST_CHARS + 1].rsplit(" ", 1)[0]
    return cut.rstrip(" .!?,;:")


def _item(entry: LogEntry, today: dt.date) -> str | None:
    words = gist(entry.user_text)
    if not words:
        return None
    try:
        at = dt.datetime.fromisoformat(entry.at)
    except ValueError:
        return None
    when = f"{spoken_on(at.date(), today)} at {spoken_time(at)}"
    line = SAID_DAYLOG_ONE.format(when=when, gist=words)
    return line[0].upper() + line[1:]


def spoken_results(entries: list[LogEntry], total: int, today: dt.date, search: Search,
                   day: dt.date | None = None, phone: bool = False) -> str:
    """The date and gist of up to READ_RESULTS matches, or the plain "nothing" line."""
    items = [line for line in (_item(e, today) for e in entries[:READ_RESULTS * 2]) if line][:READ_RESULTS]
    if total == 0 or not items:
        if day is not None and search.topic:
            return SAID_DAYLOG_NOTHING_BOTH.format(when=spoken_on(day, today))
        if day is not None:
            return SAID_DAYLOG_NOTHING_DAY.format(day=spoken_day(day, today))
        return SAID_DAYLOG_NOTHING_TOPIC
    if total == 1:
        return items[0]
    joined = " ".join(items)
    if total <= READ_RESULTS:
        return SAID_DAYLOG_FEW.format(n=total, items=joined)
    return (SAID_DAYLOG_MANY_PHONE if phone else SAID_DAYLOG_MANY).format(total=total, items=joined)


def keep_days(value: int) -> int:
    return max(MIN_KEEP_DAYS, min(MAX_KEEP_DAYS, value))
