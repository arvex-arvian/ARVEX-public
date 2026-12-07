"""Timers (#92): adding, asking, cancelling and the stopwatch (#708), as methods TimerSkill inherits.

Split out of timers.py (#1746). TimerSkill itself stays in timers.py so the loader finds it; it owns the state
these methods read (`items`, `stopwatch`, `_clock`, `_next_id`, ...), `_send` and `_ensure_checker`.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta

from ._timers_tools import _clean_label
from ._timers_words import (
    MAX_ITEMS,
    MAX_SECONDS,
    MIN_SECONDS,
    SAID_NO_ALARMS,
    SAID_NO_LENGTH,
    SAID_NO_STOPWATCH,
    SAID_NO_TIMERS,
    SAID_NOT_FOUND,
    SAID_STOPWATCH_RUNNING,
    SAID_STOPWATCH_STARTED,
    SAID_TOO_LONG,
    SAID_TOO_MANY,
    SAID_TOO_SHORT,
    Item,
    Stopwatch,
    TimerError,
    _day_word,
    _join,
    _join_or,
    _matches,
    _name,
    _parse_clock,
    _timer_noun,
    spoken_clock,
    spoken_duration,
)


class _TimerSkillParts:
    # -- adding

    def _add(self, kind: str, label: str, ends: datetime, total_s: int, guest: bool = False) -> Item:
        if len(self.items) >= MAX_ITEMS:
            raise TimerError(SAID_TOO_MANY)
        item = Item(self._next_id, kind, label, ends, total_s, guest)
        self._next_id += 1
        self.items.append(item)
        return item

    async def set_timer(self, seconds: object, label: object = None, guest: bool = False) -> tuple[str, bool]:
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not math.isfinite(seconds) \
                or seconds <= 0:
            return SAID_NO_LENGTH, False
        if seconds < MIN_SECONDS:
            return SAID_TOO_SHORT, False
        if seconds > MAX_SECONDS:
            return SAID_TOO_LONG, False
        total = int(round(seconds))
        name = _clean_label(label)
        try:
            self._add("timer", name, self._clock() + timedelta(seconds=total), total, guest)
        except TimerError as exc:
            return str(exc), False
        self._ensure_checker()
        await self._send()
        head = f"{name.capitalize()} timer set." if name else "Timer set."
        return f"{head} {spoken_duration(total)}.", True

    async def set_alarm(self, at: object, label: object = None) -> tuple[str, bool]:
        try:
            hour, minute = _parse_clock(at)
        except TimerError as exc:
            return str(exc), False
        now = self._clock()
        ends = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if ends <= now:
            ends += timedelta(days=1)
        total = max(MIN_SECONDS, int((ends - now).total_seconds()))
        try:
            item = self._add("alarm", _clean_label(label), ends, total)
        except TimerError as exc:
            return str(exc), False
        self._ensure_checker()
        await self._send()
        return f"Alarm set for {spoken_clock(item.ends)} {_day_word(item.ends, now)}.", True

    # -- asking

    def _remaining(self, item: Item, now: datetime) -> int:
        return max(1, math.ceil((item.ends - now).total_seconds()))

    def left(self, name: str = "", guest: bool = False) -> str:
        now = self._clock()
        items = sorted((i for i in self.items if i.guest or not guest), key=lambda i: i.ends)
        if name:
            items = [i for i in items if _matches(i, name)]
            if not items:
                return SAID_NOT_FOUND
        timers = [i for i in items if i.kind == "timer"]
        alarms = [i for i in items if i.kind == "alarm"]
        if not items:
            return SAID_NO_TIMERS
        sentences = []
        if timers:
            parts = []
            for item in timers:
                left = spoken_duration(self._remaining(item, now))
                if len(timers) == 1 and not item.label:
                    parts.append(f"{left} left")
                else:
                    parts.append(f"{left} on the {_name(item)} timer")
            sentences.append(_join(parts) + ".")
        for item in alarms:
            sentences.append(f"Your alarm is set for {spoken_clock(item.ends)} {_day_word(item.ends, now)}.")
        return " ".join(sentences)

    # -- cancelling

    async def cancel(self, name: str = "", kind: str = "", guest: bool = False) -> tuple[str, bool]:
        pool = [i for i in sorted(self.items, key=lambda i: i.ends)
                if (not kind or i.kind == kind) and (i.guest or not guest)]  # a guest touches only guest timers
        if not pool:
            return (SAID_NO_ALARMS if kind == "alarm" else SAID_NO_TIMERS), False
        if name:
            pool = [i for i in pool if _matches(i, name)]
            if not pool:
                return SAID_NOT_FOUND, False
        if len(pool) > 1:
            names = [_name(i) for i in pool]
            return f"Which one, {_join_or(names)}?", False
        item = pool[0]
        self.items.remove(item)
        await self._send()
        return f"Cancelled the {_timer_noun(item)}.", True

    # -- the stopwatch (#708): one at most, worked out from `started`, so it needs no checker

    def _own_stopwatch(self, guest: bool) -> Stopwatch | None:
        sw = self.stopwatch
        return sw if sw is not None and (sw.guest or not guest) else None

    def _elapsed(self, sw: Stopwatch) -> str:
        return spoken_duration(int((self._clock() - sw.started).total_seconds()))

    async def start_stopwatch(self, guest: bool = False) -> tuple[str, bool]:
        if self.stopwatch is not None:  # never reset, whoever started it
            return SAID_STOPWATCH_RUNNING, False
        self.stopwatch = Stopwatch(self._next_id, self._clock(), guest)
        self._next_id += 1
        await self._send()
        return SAID_STOPWATCH_STARTED, True

    def stopwatch_time(self, guest: bool = False) -> str:
        sw = self._own_stopwatch(guest)
        return SAID_NO_STOPWATCH if sw is None else f"{self._elapsed(sw)}."

    async def stop_stopwatch(self, guest: bool = False) -> tuple[str, bool]:
        sw = self._own_stopwatch(guest)
        if sw is None:
            return SAID_NO_STOPWATCH, False
        said = f"Stopwatch stopped at {self._elapsed(sw)}."
        self.stopwatch = None
        await self._send()
        return said, True
