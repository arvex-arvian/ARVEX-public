"""Timers (#92) and the stopwatch (#708): the limits, the items and every sentence ARVEX says.

Split out of timers.py (#1746); timers.py re-exports every name here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

MIN_SECONDS = 1
MAX_SECONDS = 24 * 60 * 60
MAX_ITEMS = 10  # timers and alarms still running together
MAX_LABEL = 30
CHECK_SECONDS = 0.5
NOTIFY_TIMEOUT = 60.0
KINDS = ("timer", "alarm")

SAID_TOO_SHORT = "A timer needs to be at least a second."
SAID_TOO_LONG = "I can only time up to 24 hours. For longer, ask me for a reminder."
SAID_TOO_MANY = "You have 10 timers and alarms already. Cancel one first."
SAID_NO_LENGTH = "How long should the timer be?"
SAID_NO_TIME = "What time should the alarm be?"
SAID_NO_TIMERS = "You have no timers running."
SAID_NO_ALARMS = "You have no alarms set."
SAID_NOT_FOUND = "I can't find a timer like that."
SAID_STOPWATCH_STARTED = "Stopwatch started."
SAID_STOPWATCH_RUNNING = "A stopwatch is already running."
SAID_NO_STOPWATCH = "You have no stopwatch running."


class TimerError(Exception):
    """A request that was refused. The message is the sentence ARVEX says."""


@dataclass(frozen=True)
class Item:
    id: int
    kind: str  # "timer" or "alarm"
    label: str  # lower case, may be empty
    ends: datetime
    total_s: int
    guest: bool = False  # set on a guest turn (#132): a guest sees and cancels only these


@dataclass(frozen=True)
class Stopwatch:
    id: int  # from the same counter as the items, so the face never gets two with one id
    started: datetime
    guest: bool = False  # as for Item: a guest sees and stops only their own


# ---------------------------------------------------------------- spoken words


def _count(n: int, unit: str) -> str:
    return f"{n} {unit}" if n == 1 else f"{n} {unit}s"


def spoken_duration(seconds: int) -> str:
    """"1 hour 5 minutes", "4 minutes 20 seconds", "1 second"."""
    hours, rest = divmod(max(1, int(seconds)), 3600)
    minutes, secs = divmod(rest, 60)
    parts = [_count(n, unit) for n, unit in ((hours, "hour"), (minutes, "minute"), (secs, "second")) if n]
    return " ".join(parts)


def _length_adjective(seconds: int) -> str:
    """"10 minute" for "Your 10 minute timer"; longer mixes keep their plurals."""
    hours, rest = divmod(int(seconds), 3600)
    minutes, secs = divmod(rest, 60)
    singles = [(n, unit) for n, unit in ((hours, "hour"), (minutes, "minute"), (secs, "second")) if n]
    if len(singles) == 1:
        return f"{singles[0][0]} {singles[0][1]}"
    return spoken_duration(seconds)


def spoken_clock(at: datetime) -> str:
    """"7 a.m.", "6:30 a.m.", "12 p.m."."""
    hour = at.hour % 12 or 12
    minutes = f":{at.minute:02d}" if at.minute else ""
    return f"{hour}{minutes} {'a.m.' if at.hour < 12 else 'p.m.'}"


def _day_word(at: datetime, now: datetime) -> str:
    delta = (at.date() - now.date()).days
    if delta == 0:
        return "today"
    if delta == 1:
        return "tomorrow"
    return at.strftime("%A")


def _name(item: Item) -> str:
    """How ARVEX refers to an item when two are running: "pasta", "10 minute", "7 a.m. alarm"."""
    if item.label:
        return item.label
    if item.kind == "alarm":
        return f"{spoken_clock(item.ends)} alarm"
    return _length_adjective(item.total_s)


def _timer_noun(item: Item) -> str:
    return f"{item.label} {item.kind}" if item.label else item.kind


def _join(parts: list[str]) -> str:
    if len(parts) <= 2:
        return ", and ".join(parts)
    return ", ".join(parts[:-1]) + ", and " + parts[-1]


def done_line(item: Item) -> str:
    if item.kind == "alarm":
        greeting = "Good morning. " if item.ends.hour < 12 else ""
        return f"{greeting}It's {spoken_clock(item.ends)}, your {_timer_noun(item)}."
    if item.label:
        return f"Your {item.label} timer is done."
    return f"Your {_length_adjective(item.total_s)} timer is done."


# ---------------------------------------------------------------- the face message


def timer_message(items: list[Item], stopwatch: Stopwatch | None = None) -> dict:
    """What the face gets. `ends_at` and `started_at` are epoch seconds; an empty list clears the ring.

    A running stopwatch comes first: `{"id", "kind": "stopwatch", "label": "", "started_at"}`.
    """
    shown: list[dict] = []
    if stopwatch is not None:
        shown.append({"id": stopwatch.id, "kind": "stopwatch", "label": "",
                      "started_at": stopwatch.started.timestamp()})
    shown += [{"id": i.id, "kind": i.kind, "label": i.label, "ends_at": i.ends.timestamp(), "total_s": i.total_s}
              for i in sorted(items, key=lambda i: i.ends)]
    return {"type": "timer", "items": shown}


# ---------------------------------------------------------------- small helpers for the skill


def _join_or(names: list[str]) -> str:
    if len(names) == 2:
        return " or ".join(names)
    return ", ".join(names[:-1]) + ", or " + names[-1]


def _matches(item: Item, name: str) -> bool:
    return name == item.label or name in item.label.split() or name == _name(item).removesuffix(" alarm")


def _parse_clock(raw: object) -> tuple[int, int]:
    if not isinstance(raw, str):
        raise TimerError(SAID_NO_TIME)
    found = re.fullmatch(r"\s*(\d{1,2})(?::(\d{2}))?\s*", raw)
    if not found:
        raise TimerError(SAID_NO_TIME)
    hour, minute = int(found.group(1)), int(found.group(2) or 0)
    if hour > 23 or minute > 59:
        raise TimerError(SAID_NO_TIME)
    return hour, minute
