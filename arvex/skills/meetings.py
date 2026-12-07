"""Free time and meeting warnings (#88): "when am I free today?", "stop warning me about meetings".

Answers come from the calendar source (today: the iPhone's "ARVEX context" Shortcut, #123) with ARVEX's own
lines and no call to Claude, so a title someone else wrote is only read out, never followed. About ten minutes
before a timed event ARVEX says "Stand-up in 10 minutes." through the notifier, once per event, even across a
restart. The on/off choice is remembered in data/meetings.json. "What's on today?" stays with phone_context.
Off with ARVEX_MEETINGS=0; the hours for free time are ARVEX_WORK_START and ARVEX_WORK_END.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from datetime import datetime, time, timedelta
from pathlib import Path

from ..config import PROJECT_ROOT
from ..notify.policy import Urgency
from ..phonecontext import shared_phone_context
from ..schedule import (
    CalendarSource,
    PhoneCalendar,
    WarningState,
    due_warnings,
    free_line,
    free_slots,
    warning_line,
    window,
)
from . import Skill, SkillContext, env_bool, env_int

log = logging.getLogger(__name__)

STATE_FILE = PROJECT_ROOT / "data" / "meetings.json"
CHECK_EVERY = 30.0  # seconds between warning checks
NOTIFY_TIMEOUT = 10.0
CALENDAR_TIMEOUT = 5.0
SAID_NO_DATA = "I don't have your calendar for that day. Run the ARVEX context Shortcut on your iPhone for today."
SAID_UNREACHABLE = "I couldn't reach your calendar."
SAID_OFF = "Meeting warnings are off."
SAID_ALREADY_OFF = "They're already off."
SAID_ON = "Meeting warnings are on. I'll tell you 10 minutes before each one."
SAID_ALREADY_ON = "They're already on, 10 minutes before each one."
SAID_STATUS_ON = "Yes, 10 minutes before each one."
SAID_STATUS_OFF = "No, meeting warnings are off. Say 'warn me about meetings again' to turn them on."
SAID_SAVE_FAILED = "I couldn't save that, so it lasts until I restart."
SAID_AFTER_HOURS = "Your working day is over for today."

_FILLER = re.compile(r"\b(?:hey|arvex|arvix|arvis|please|can you|could you|will you|would you|tell me|now)\b")
_FREE = re.compile(r"when am i free(?: (today|tomorrow))?|am i free (today|tomorrow)|what free time do i have"
                   r"(?: (today|tomorrow))?|(?:any|do i have any) free time(?: (today|tomorrow))?")
_OFF = re.compile(r"stop warning me about meetings|turn off meeting (?:warnings|alerts)|no more meeting "
                  r"(?:warnings|alerts)|meeting warnings off")
_ON = re.compile(r"turn meeting (?:warnings|alerts) (?:back )?on|warn me about meetings(?: again)?|"
                 r"meeting warnings on")
_STATUS = re.compile(r"are meeting (?:warnings|alerts) on")


def _plain(text: str) -> str:
    t = re.sub(r"[^\w\s]", " ", text.lower())
    return " ".join(_FILLER.sub(" ", t).split())


def _local_now() -> datetime:
    return datetime.now().astimezone()


class MeetingsSkill(Skill):
    name = "meetings"

    def __init__(self, source: CalendarSource | None = None, state_file: Path | None = None,
                 clock: Callable[[], datetime] = _local_now, run_checker: bool = True) -> None:
        self.source: CalendarSource = source if source is not None else PhoneCalendar(shared_phone_context())
        self.state_file = state_file or STATE_FILE
        self.clock = clock
        self._run_checker = run_checker
        self.state: WarningState | None = None
        self.start, self.end = time(9), time(18)
        self._ctx: SkillContext | None = None
        self._task: asyncio.Task | None = None

    def setup(self, ctx: SkillContext) -> bool:
        if not env_bool("ARVEX_MEETINGS", True):
            return False
        start = min(max(env_int("ARVEX_WORK_START", 9), 0), 23)
        end = min(max(env_int("ARVEX_WORK_END", 18), start + 1), 24)
        self.start, self.end = time(start), time(23, 59) if end == 24 else time(end)
        self.state = WarningState(self.state_file)
        self._ctx = ctx
        if self._run_checker:
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return True  # no main loop (a test or a one-off command): answers work, warnings don't run
            self._task = loop.create_task(self._loop(), name="arvex-meetings")
        return True

    async def close(self) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    def match(self, text: str):
        t = _plain(text)
        if found := _FREE.fullmatch(t):
            return ("free", next((g for g in found.groups() if g), "today"))
        if _OFF.fullmatch(t):
            return ("off", None)
        if _ON.fullmatch(t):
            return ("on", None)
        if _STATUS.fullmatch(t):
            return ("status", None)
        return None

    async def run(self, ctx: SkillContext, request) -> str:
        action, day_word = request
        if action == "free":
            return await self.free(day_word)
        assert self.state is not None
        if action == "status":
            return SAID_STATUS_ON if self.state.on else SAID_STATUS_OFF
        want = action == "on"
        if self.state.on == want:
            return SAID_ALREADY_ON if want else SAID_ALREADY_OFF
        self.state.on = want
        said = SAID_ON if want else SAID_OFF
        try:
            await asyncio.to_thread(self.state.save)
        except OSError:
            log.warning("Couldn't save the meeting warning choice")
            return f"{said} {SAID_SAVE_FAILED}"
        return said

    async def free(self, day_word: str) -> str:
        now = self.clock()
        day = now.date() + timedelta(days=1 if day_word == "tomorrow" else 0)
        try:
            events = await asyncio.wait_for(self.source.events_on(day), CALENDAR_TIMEOUT)
        except Exception as exc:  # noqa: BLE001 - a timeout or the adapter's error; never the titles
            log.warning("The calendar didn't answer (%s)", type(exc).__name__)
            return SAID_UNREACHABLE
        if events is None:
            return SAID_NO_DATA
        lo, hi = window(day, self.start, self.end, now)
        if lo >= hi:
            return SAID_AFTER_HOURS
        return free_line(free_slots(events, lo, hi), day_word, lo, hi)

    # --- the warning checker -------------------------------------------------------------------------------

    async def tick(self) -> bool:
        """One check. True when a warning went out."""
        state, ctx = self.state, self._ctx
        if state is None or not state.on or ctx is None or ctx.notifier is None:
            return False
        now = self.clock()
        try:
            events = await asyncio.wait_for(self.source.events_on(now.date()), CALENDAR_TIMEOUT)
        except Exception as exc:  # noqa: BLE001
            log.warning("The calendar didn't answer for the meeting check (%s)", type(exc).__name__)
            return False
        due = due_warnings(events or [], now, set(state.warned))
        if not due:
            return False
        state.mark(due, now)  # marked first, so a slow or failed delivery is never repeated
        try:
            await asyncio.to_thread(state.save)
        except OSError:
            log.warning("Couldn't save which meetings were warned about")
        try:
            await asyncio.wait_for(ctx.notifier.notify(warning_line(due), Urgency.NORMAL), NOTIFY_TIMEOUT)
        except Exception as exc:  # noqa: BLE001 - one failed delivery never stops the checker
            log.warning("A meeting warning could not be delivered (%s)", type(exc).__name__)
        log.info("Meeting warning: %d event(s)", len(due))
        return True

    async def _loop(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:  # noqa: BLE001
                log.exception("The meeting check failed; trying again")
            await asyncio.sleep(CHECK_EVERY)
