"""Reminders (#90): times, the sentences built from them and "snooze" as a spoken command (split out in #1746)."""

from __future__ import annotations

import asyncio
import logging
import math
import re
from datetime import datetime, timedelta

from . import strip_fillers
from ._reminders_base import _DAYS, _MONTHS, _SECONDS, DEFAULT_SNOOZE, DIGEST_COUNT, DIGEST_TEXT, Reminder

log = logging.getLogger(f"{__package__}.reminders")  # the same logger as before the split

# ---------------------------------------------------------------- times


def _iso(value: datetime) -> str:
    return value.strftime(_SECONDS)


def _strip(value: datetime) -> datetime:
    return value.replace(microsecond=0)


def next_due(due: datetime, repeat: str, now: datetime) -> datetime | None:
    """The first slot strictly after `now` (wall-clock, no offset); None for a one-off.

    weekly keeps the weekday of `due`; weekdays is Monday to Friday at the time of day of `due`.
    A week off gives one slot, not seven.
    """
    if repeat not in ("daily", "weekly", "weekdays"):
        return None
    step = timedelta(days=7 if repeat == "weekly" else 1)
    slot = due
    if slot <= now:
        skip = max(0, (now.date() - slot.date()).days // step.days)
        slot += step * skip
        while slot <= now:
            slot += step
    while repeat == "weekdays" and slot.weekday() >= 5:
        slot += step
    return slot


def _clock(value: datetime) -> str:
    if value.minute == 0 and value.hour in (0, 12):
        return "midnight" if value.hour == 0 else "noon"
    suffix = "a.m." if value.hour < 12 else "p.m."
    hour = value.hour % 12 or 12
    return f"{hour}:{value.minute:02d} {suffix}" if value.minute else f"{hour} {suffix}"


def _ordinal(n: int) -> str:
    if 10 <= n % 100 <= 20:
        return f"{n}th"
    return f"{n}{({1: 'st', 2: 'nd', 3: 'rd'}).get(n % 10, 'th')}"


def _day(value: datetime) -> str:
    return f"{_DAYS[value.weekday()]} the {_ordinal(value.day)} of {_MONTHS[value.month - 1]}"


def spoken_when(due: datetime, now: datetime, repeat: str = "none") -> str:
    """British, 12-hour: "Tomorrow, Tuesday, at 10 a.m." or "Every Monday at 9 a.m."."""
    at = _clock(due)
    if repeat == "daily":
        return f"Every day at {at}"
    if repeat == "weekly":
        return f"Every {_DAYS[due.weekday()]} at {at}"
    if repeat == "weekdays":
        return f"Every weekday at {at}"
    ahead = (due - now).total_seconds()
    if 0 <= ahead < 3600:
        minutes = max(1, math.ceil(ahead / 60))
        return f"In {minutes} minute{'s' if minutes != 1 else ''}, at {at}"
    days = (due.date() - now.date()).days
    if days == 0:
        return f"Today at {at}"
    if days == 1:
        return f"Tomorrow, {_DAYS[due.weekday()]}, at {at}"
    if 2 <= days <= 6:
        return f"On {_DAYS[due.weekday()]} at {at}"
    return f"On {_day(due)} at {at}"


def _lower_first(text: str) -> str:
    return text[:1].lower() + text[1:]


def _first_one(due: datetime, now: datetime) -> str:
    """" The first one is ..." for a repeating reminder, empty when the first one is today."""
    days = (due.date() - now.date()).days
    if days <= 0:
        return ""
    if days == 1:
        return " The first one is tomorrow."
    if days <= 6:
        return f" The first one is on {_DAYS[due.weekday()]}."
    if days == 7:
        return f" The first one is next {_DAYS[due.weekday()]}."
    return f" The first one is on {_day(due)}."


def _said_text(text: str, limit: int | None = None) -> str:
    text = " ".join(text.split()).rstrip(".!?, ")
    if limit and len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0].rstrip(".!?,; ") or text[:limit]
    return text


def _sentence(text: str) -> str:
    return text if text.endswith(".") else text + "."


def reminder_line(item: Reminder) -> str:
    return f"Reminder: {_said_text(item.text)}."


def missed_line(items: list[Reminder], now: datetime) -> str:
    if len(items) == 1:
        when = _lower_first(spoken_when(items[0].due, now))
        return _sentence(f"While I was off, you missed a reminder: {_said_text(items[0].text)}, due {when}")
    shown = [_said_text(i.text, DIGEST_TEXT) for i in items[:DIGEST_COUNT]]
    rest = len(items) - DIGEST_COUNT
    tail = f"; and {rest} more." if rest > 0 else "."
    return f"You missed {len(items)} reminders while I was off: {'; '.join(shown)}{tail}"


def _lateness(due: datetime, now: datetime) -> timedelta:
    """How late `due` is. The smaller of the wall-clock and real gaps, so a clock change is not lateness."""
    wall = now - due
    try:
        real = timedelta(seconds=now.timestamp() - due.timestamp())
    except (OverflowError, OSError, ValueError):
        return wall
    return min(wall, real)


def _log_failure(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.error("The reminder checker stopped", exc_info=task.exception())


# ---------------------------------------------------------------- "snooze" as a spoken command

_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "five": 5, "ten": 10, "fifteen": 15, "twenty": 20,
          "thirty": 30, "forty five": 45, "half an": 0.5, "half a": 0.5}
_AMOUNT = "|".join(sorted((re.escape(w) for w in _WORDS), key=len, reverse=True))
_SNOOZE = re.compile(
    rf"snooze(?: it| that| them| the reminder)?"
    rf"(?: for (?P<n>\d{{1,4}}|{_AMOUNT}) (?P<unit>minutes?|mins?|hours?|hrs?))?")


def _plain(text: str) -> str:
    return strip_fillers(text)


def snooze_minutes(text: str) -> int | None:
    """Minutes asked for by a whole "snooze ..." command, or None if `text` is anything else."""
    found = _SNOOZE.fullmatch(_plain(text))
    if not found:
        return None
    if found.group("n") is None:
        return DEFAULT_SNOOZE
    n = _WORDS[found.group("n")] if found.group("n") in _WORDS else int(found.group("n"))
    minutes = n * (60 if found.group("unit").startswith("h") else 1)
    return int(minutes) if minutes >= 1 else None
