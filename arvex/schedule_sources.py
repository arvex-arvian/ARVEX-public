"""Where calendar events come from (#88, #123), split from schedule.py (#1734).

`arvex.schedule` re-exports every name here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Protocol

from .phonecontext import PhoneContext


@dataclass(frozen=True)
class CalendarEvent:
    title: str
    start: datetime  # tz-aware, local
    end: datetime
    all_day: bool = False
    declined: bool = False


class CalendarSource(Protocol):
    async def events_on(self, day: date) -> list[CalendarEvent] | None:
        """That day's events, or None when this source knows nothing about the day."""
        ...


class FakeCalendar:
    """In-memory events for tests. ``error`` makes every call fail."""

    def __init__(self, events: list[CalendarEvent] | None = None, error: Exception | None = None,
                 days: set[date] | None = None) -> None:
        self.events = list(events or [])
        self.error = error
        self.days = days  # None: knows every day

    async def events_on(self, day: date) -> list[CalendarEvent] | None:
        if self.error:
            raise self.error
        if self.days is not None and day not in self.days:
            return None
        return [e for e in self.events if e.start.date() <= day <= (e.end - timedelta(microseconds=1)).date()]


class PhoneCalendar:
    """What the iPhone sent today. It knows no other day."""

    def __init__(self, context: PhoneContext) -> None:
        self.context = context

    async def events_on(self, day: date) -> list[CalendarEvent] | None:
        data = self.context.today()
        if data is None or day != self.context.clock().date():
            return None
        return [CalendarEvent(e.title, e.start, e.end, e.all_day) for e in data[1]]
