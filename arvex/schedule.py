"""Calendar answers that need no Claude call (#88): free time in working hours, and the 10-minute warning.

`CalendarSource` is the small read side of the calendar adapter in `docs/design/email-calendar.md`. Today the
only real source is the iPhone's "ARVEX context" Shortcut (`PhoneCalendar`, today only, #123); a Google or
Microsoft adapter can implement the same method later, and writing to a Google or Microsoft calendar waits for
that (it needs a sign-in that can write). Events are added through the phone Shortcut (#9). Titles are only ever
read out by ARVEX's own lines: they never go to Claude or the log.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import date, datetime, time, timedelta
from pathlib import Path

from .schedule_sources import CalendarEvent, CalendarSource, FakeCalendar, PhoneCalendar  # noqa: F401

WARN_BEFORE = timedelta(minutes=10)
MAX_GAPS = 3
MIN_GAP = timedelta(minutes=15)  # a shorter gap isn't free time worth saying
MAX_TITLE = 60
KEEP_WARNED = timedelta(days=2)


def said_title(title: str) -> str:
    """The title as one plain line, trimmed; "a meeting" when there is nothing to say."""
    text = " ".join("".join(ch if ch.isprintable() else " " for ch in title).split())
    if not any(ch.isalnum() for ch in text):
        return "a meeting"
    return text if len(text) <= MAX_TITLE else text[:MAX_TITLE].rsplit(" ", 1)[0]


def window(day: date, start: time, end: time, now: datetime) -> tuple[datetime, datetime]:
    """The hours looked at for free time: working hours, and today not before now."""
    lo, hi = datetime.combine(day, start, now.tzinfo), datetime.combine(day, end, now.tzinfo)
    if now.date() == day:
        lo = min(max(lo, now.replace(second=0, microsecond=0)), hi)
    return lo, hi


def free_slots(events: list[CalendarEvent], lo: datetime, hi: datetime) -> list[tuple[datetime, datetime]]:
    """The gaps of at least MIN_GAP between timed events from `lo` to `hi`, in day order."""
    busy = sorted((max(e.start, lo), min(e.end, hi)) for e in events
                  if not e.all_day and not e.declined and e.end > lo and e.start < hi)
    gaps, cursor = [], lo
    for b_start, b_end in busy:
        if b_start - cursor >= MIN_GAP:
            gaps.append((cursor, b_start))
        cursor = max(cursor, b_end)
    if hi - cursor >= MIN_GAP:
        gaps.append((cursor, hi))
    return gaps


def spoken_time(at: datetime) -> str:
    """"9", "half past 9", "quarter past 2", "quarter to 4", "4:10", "noon"."""
    if at.hour == 12 and at.minute == 0:
        return "noon"
    hour = at.hour % 12 or 12
    if at.minute == 0:
        return str(hour)
    if at.minute == 30:
        return f"half past {hour}"
    if at.minute == 15:
        return f"quarter past {hour}"
    if at.minute == 45:
        return f"quarter to {(at.hour + 1) % 12 or 12}"
    return f"{hour}:{at.minute:02d}"


def _and(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + f", and {parts[-1]}"


def free_line(gaps: list[tuple[datetime, datetime]], day_word: str, lo: datetime, hi: datetime) -> str:
    """"Today you're free until 11, from 1 to 3, and after half past 4." The three longest gaps, in day order.

    `lo` and `hi` are the hours looked at (`lo` is now, later today), so a gap from `lo` is "until" and a gap
    to `hi` is "after".
    """
    day = day_word[:1].upper() + day_word[1:]
    if not gaps:
        return f"{day}'s full until {spoken_time(hi)}, I'm afraid."
    if len(gaps) == 1 and gaps[0] == (lo, hi):
        return f"{day}'s clear until {spoken_time(hi)}." if day_word == "today" and lo.minute else \
            f"{day}'s clear from {spoken_time(lo)} to {spoken_time(hi)}."
    longest = sorted(sorted(gaps, key=lambda g: g[1] - g[0], reverse=True)[:MAX_GAPS])
    parts = []
    for g_start, g_end in longest:
        if g_start == lo:
            parts.append(f"until {spoken_time(g_end)}")
        elif g_end == hi:
            parts.append(f"after {spoken_time(g_start)}")
        else:
            parts.append(f"from {spoken_time(g_start)} to {spoken_time(g_end)}")
    more = len(gaps) - MAX_GAPS
    tail = f", plus {more} shorter gap{'s' if more > 1 else ''}" if more > 0 else ""
    return f"{day} you're free {_and(parts)}{tail}."


def due_warnings(events: list[CalendarEvent], now: datetime, warned: set[str]) -> list[CalendarEvent]:
    """Timed events starting in the next ten minutes that haven't been warned about."""
    return [e for e in events if not e.all_day and not e.declined and now < e.start <= now + WARN_BEFORE
            and event_key(e) not in warned]


def warning_line(events: list[CalendarEvent]) -> str:
    """"Stand-up in 10 minutes." / "Stand-up and design review, both in 10 minutes."."""
    names = [n for n in dict.fromkeys(said_title(e.title) for e in events) if n != "a meeting"]
    if not names:
        return "You have a meeting in 10 minutes."
    first = names[0][:1].upper() + names[0][1:]
    if len(names) == 1:
        return f"{first} in 10 minutes."
    if len(names) == 2:
        return f"{first} and {names[1]}, both in 10 minutes."
    return f"{_and([first, *names[1:]])}, all in 10 minutes."


def event_key(event: CalendarEvent) -> str:
    """A stable id for "already warned" that holds no title in plain text."""
    raw = f"{event.start.isoformat()}|{event.title}".encode()
    return hashlib.sha256(raw).hexdigest()[:24]


class WarningState:
    """The on/off switch and which events were warned, kept in a small JSON file so a restart doesn't repeat."""

    def __init__(self, path: Path, default_on: bool = True) -> None:
        self.path = path
        self.on = default_on
        self.warned: dict[str, str] = {}  # key -> ISO start
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(data, dict):
            if isinstance(data.get("on"), bool):
                self.on = data["on"]
            if isinstance(data.get("warned"), dict):
                self.warned = {str(k): str(v) for k, v in data["warned"].items()}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"on": self.on, "warned": self.warned}), encoding="utf-8")
        os.replace(tmp, self.path)

    def mark(self, events: list[CalendarEvent], now: datetime) -> None:
        for e in events:
            self.warned[event_key(e)] = e.start.isoformat()
        cutoff = now - KEEP_WARNED
        kept = {}
        for key, when in self.warned.items():
            try:
                if datetime.fromisoformat(when) >= cutoff:
                    kept[key] = when
            except (ValueError, TypeError):
                continue
        self.warned = kept
