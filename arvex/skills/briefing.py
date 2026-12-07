"""Morning briefing (#91): "good morning", "brief me", "morning briefing".

ARVEX's own lines, with no call to Claude: a greeting, the weather for ARVEX_CITY (or the city the iPhone sent),
what's left on today's calendar from the iPhone (#123), today's reminders (#90), and how much free time is left
(#88). Each part is looked up at the same time with its own short limit; a part that is missing or slow is left
out, so the briefing is never slow and never fails as a whole. Event titles and reminder text are only read out.
Off with ARVEX_BRIEFING=0.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from datetime import datetime, time

from ..phonecontext import PhoneContext, shared_phone_context
from ..schedule import PhoneCalendar, free_line, free_slots, window
from ..store import Store
from ..tools.weather import Forecast, WeatherTool
from . import Skill, SkillContext, env_bool, env_int
from .phone_context import day_line
from .reminders import ReminderBook, _clock, _said_text

log = logging.getLogger(__name__)

PART_TIMEOUT = 4.0  # seconds each part may take; the weather is the only one that goes online
MAX_REMINDERS = 3

_FILLER = re.compile(r"\b(?:hey|ok|okay|arvex|arvix|arvis|please|can you|could you|will you|would you|"
                     r"give me|me|my|the|now|sir)\b")
_ASK = re.compile(r"good morning|(?:morning |daily )?briefing(?: please)?|brief|run briefing|catch up"
                  r"|what s plan for today")  # matched after the fillers are gone


def _plain(text: str) -> str:
    t = re.sub(r"[^\w\s]", " ", text.lower())
    return " ".join(_FILLER.sub(" ", t).split())


def _local_now() -> datetime:
    return datetime.now().astimezone()


def greeting(now: datetime) -> str:
    if now.hour < 12:
        return "Good morning."
    return "Good afternoon." if now.hour < 18 else "Good evening."


def weather_line(found: Forecast) -> str:
    place = found.place.split(",")[0]
    return f"In {place} it's {found.now} degrees and {found.sky}, with a high of {found.high} and a low of {found.low}."


def reminders_line(items, now: datetime) -> str:
    """Today's reminders still to come, at most three: "Two reminders today: call Mum at 5 p.m. and ..."."""
    today = [r for r in items if r.due.date() == now.date() and r.due >= now.replace(tzinfo=None)]
    if not today:
        return ""
    parts = [f"{_said_text(r.text, 60)} at {_clock(r.due)}" for r in today[:MAX_REMINDERS]]
    joined = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + f" and {parts[-1]}"
    count = len(today)
    head = "One reminder today" if count == 1 else f"{count} reminders today"
    more = f", and {count - MAX_REMINDERS} more" if count > MAX_REMINDERS else ""
    line = f"{head}: {joined}{more}"
    return line if line.endswith(".") else line + "."


class BriefingSkill(Skill):
    name = "briefing"

    def __init__(self, context: PhoneContext | None = None, weather: WeatherTool | None = None,
                 book: ReminderBook | None = None, clock: Callable[[], datetime] = _local_now) -> None:
        self.context = context if context is not None else shared_phone_context()
        self.weather = weather
        self.book = book
        self.clock = clock
        self.city = ""
        self.start, self.end = time(9), time(18)

    def setup(self, ctx: SkillContext) -> bool:
        if not env_bool("ARVEX_BRIEFING", True):
            return False
        self.city = str(getattr(ctx.settings, "city", "") or "").strip()
        if self.weather is None:
            self.weather = WeatherTool(self.city)
        if self.book is None:
            path = getattr(ctx.settings, "db_path", None)
            if path is not None:
                try:
                    self.book = ReminderBook(Store(path))
                except Exception as exc:  # noqa: BLE001 - no reminders in the briefing, nothing else changes
                    log.info("The briefing can't read reminders (%s)", type(exc).__name__)
        start = min(max(env_int("ARVEX_WORK_START", 9), 0), 23)
        end = min(max(env_int("ARVEX_WORK_END", 18), start + 1), 23)
        self.start, self.end = time(start), time(end)
        return True

    def match(self, text: str):
        return "brief" if _ASK.fullmatch(_plain(text)) else None

    async def run(self, ctx: SkillContext, request) -> str:
        now = self.clock()
        parts = await asyncio.gather(self._part(self._weather), self._part(self._calendar, now),
                                     self._part(self._reminders, now), self._part(self._free, now))
        return " ".join([greeting(now), *(p for p in parts if p)])

    async def _part(self, fn, *args) -> str:
        try:
            return await asyncio.wait_for(fn(*args), PART_TIMEOUT)
        except Exception as exc:  # noqa: BLE001 - one missing part never spoils the briefing
            log.info("A briefing part was left out (%s)", type(exc).__name__)
            return ""

    async def _weather(self) -> str:
        data = self.context.today()
        city = self.city or (data[0] if data else "")
        if not city or self.weather is None:
            return ""
        found = await self.weather.forecast(city)
        return weather_line(found) if found is not None else ""

    async def _calendar(self, now: datetime) -> str:
        if self.context.today() is None:
            return ""
        return day_line(self.context)

    async def _reminders(self, now: datetime) -> str:
        if self.book is None:
            return ""
        items = await asyncio.to_thread(self.book.pending)
        return reminders_line(items, now)

    async def _free(self, now: datetime) -> str:
        events = await PhoneCalendar(self.context).events_on(now.date())
        if events is None or not events:
            return ""
        lo, hi = window(now.date(), self.start, self.end, now)
        if lo >= hi:
            return ""
        return free_line(free_slots(events, lo, hi), "today", lo, hi)

