"""The autopilot routine's schedules (#973): every hour, daily, on set weekdays, or monthly, at HH:MM.

Moved out of `routine.py` (#1735); `from arvex.autopilot.routine import Daily` still works.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from datetime import time as dtime
from typing import Protocol

MON, TUE, WED, THU, FRI, SAT, SUN = range(7)
DEFAULT_DAYS = (MON, WED, FRI)


class Schedule(Protocol):
    def latest(self, now: datetime) -> datetime:
        """The most recent slot at or before `now`."""
        ...

    def after(self, now: datetime) -> datetime:
        """The first slot after `now`."""
        ...


@dataclass(frozen=True)
class Hourly:
    def latest(self, now: datetime) -> datetime:
        return now.replace(minute=0, second=0, microsecond=0)

    def after(self, now: datetime) -> datetime:
        return self.latest(now) + timedelta(hours=1)


@dataclass(frozen=True)
class Daily:
    at: dtime

    def latest(self, now: datetime) -> datetime:
        today = datetime.combine(now.date(), self.at)
        return today if today <= now else today - timedelta(days=1)

    def after(self, now: datetime) -> datetime:
        return self.latest(now) + timedelta(days=1)


@dataclass(frozen=True)
class Weekly:
    """N times a week: on each of `days` (0 = Monday) at `at`."""

    days: tuple[int, ...] = DEFAULT_DAYS
    at: dtime = dtime(9, 0)

    def __post_init__(self) -> None:
        if not self.days or any(d not in range(7) for d in self.days):
            raise ValueError("A weekly schedule needs one or more weekdays, 0 (Monday) to 6 (Sunday).")

    @property
    def times(self) -> int:
        return len(set(self.days))

    def latest(self, now: datetime) -> datetime:
        for back in range(8):
            slot = datetime.combine(now.date() - timedelta(days=back), self.at)
            if slot.weekday() in self.days and slot <= now:
                return slot
        raise AssertionError("unreachable: a week always holds one of the days")

    def after(self, now: datetime) -> datetime:
        for ahead in range(8):
            slot = datetime.combine(now.date() + timedelta(days=ahead), self.at)
            if slot.weekday() in self.days and slot > now:
                return slot
        raise AssertionError("unreachable: a week always holds one of the days")


@dataclass(frozen=True)
class Monthly:
    """Once a month: on `day` of each month at `at`. In a month too short for `day`, its last day."""

    day: int = 1
    at: dtime = dtime(9, 0)

    def __post_init__(self) -> None:
        if self.day not in range(1, 32):
            raise ValueError("A monthly schedule needs a day of the month, 1 to 31.")

    def _slot(self, year: int, month: int) -> datetime:
        last = calendar.monthrange(year, month)[1]
        return datetime.combine(date(year, month, min(self.day, last)), self.at)

    def latest(self, now: datetime) -> datetime:
        slot = self._slot(now.year, now.month)
        if slot <= now:
            return slot
        return self._slot(now.year - 1, 12) if now.month == 1 else self._slot(now.year, now.month - 1)

    def after(self, now: datetime) -> datetime:
        slot = self._slot(now.year, now.month)
        if slot > now:
            return slot
        return self._slot(now.year + 1, 1) if now.month == 12 else self._slot(now.year, now.month + 1)
