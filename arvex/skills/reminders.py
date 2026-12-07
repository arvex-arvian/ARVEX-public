"""Reminders that survive a restart (#90): "remind me to call the bank tomorrow at 10", "snooze".

Claude turns the spoken time into a local ISO time for the `add_reminder` tool; the words ARVEX says
back are built here from what was saved, never by Claude. A background task checks every 15 s and
delivers through the notifier (voice, toast or phone, quiet hours), so delivery and "snooze" need no
Claude call. Reminders live in the `reminders` table of the local database (migration 6).

Times are local wall-clock with no offset, so "every Monday at 9" stays at 9 across a clock change.
Delivery is at most once: a row is moved on (or marked done) before it is announced, so a hung or
crashed notifier can never repeat a reminder every 15 s. Turn the skill off with ARVEX_REMINDERS=0.
"""

from __future__ import annotations

import asyncio
import logging
import math  # noqa: F401
import re  # noqa: F401
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass  # noqa: F401
from datetime import datetime, timedelta  # noqa: F401

from ..notify.policy import Urgency
from ..store import Store, StoreError
from ..tools import Tier, Tool, ToolContext, ToolResult  # noqa: F401
from . import Skill, SkillContext, env_bool, strip_fillers  # noqa: F401

# Moved to the _reminders_* modules (#1746) and re-exported here, packed so this file stays short.
# isort: off
from ._reminders_base import (  # noqa: F401
    _DAYS, _MONTHS, _SECONDS, CHECK_SECONDS, DEFAULT_SNOOZE, DIGEST_COUNT, DIGEST_TEXT, LATE, MAX_LISTED, MAX_PENDING,
    MAX_SNOOZE, MAX_TEXT, NOTIFY_TIMEOUT, REPEATS, SAID_BAD_REPEAT, SAID_BAD_TIME, SAID_NO_TEXT, SAID_NONE,
    SAID_NOT_FOUND, SAID_NOTHING_TO_SNOOZE, SAID_PAST, SAID_SAVE_FAILED, SAID_SNOOZE_TOO_LONG, SAID_TOO_LONG,
    SAID_TOO_MANY, SNOOZE_WINDOW, WAIT_FOR_NOTIFIER, Reminder, ReminderError)
from ._reminders_book import ReminderBook, _row  # noqa: F401
from ._reminders_times import (  # noqa: F401
    _AMOUNT, _SNOOZE, _WORDS, _clock, _day, _first_one, _iso, _lateness, _lower_first, _ordinal, _plain, _said_text,
    _log_failure, _sentence, _strip, missed_line, next_due, reminder_line, snooze_minutes, spoken_when)
from ._reminders_tools import (  # noqa: F401
    _item_id, _parse_due, _ReminderTool, AddReminderTool, CancelReminderTool, ListRemindersTool, SnoozeReminderTool)
# isort: on

log = logging.getLogger(__name__)


# ---------------------------------------------------------------- the skill
class ReminderSkill(Skill):
    name = "reminders"

    def __init__(self, clock: Callable[[], datetime] = datetime.now, interval: float = CHECK_SECONDS,
                 run_checker: bool = True) -> None:
        self._clock = clock
        self._interval = interval
        self._run_checker = run_checker
        self._ctx: SkillContext = SkillContext()
        self.book: ReminderBook | None = None
        self._executor: ThreadPoolExecutor | None = None
        self._task: asyncio.Task | None = None

    def setup(self, ctx: SkillContext) -> bool:
        self._ctx = ctx
        if not env_bool("ARVEX_REMINDERS", True):
            return False
        path = getattr(ctx.settings, "db_path", None)
        if path is None:
            return False
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            log.info("Reminders need ARVEX's main loop; they are off for this command")
            return False
        try:
            store = Store(path)
        except (StoreError, OSError) as exc:
            log.warning("The database didn't open (%s), so reminders are off.", exc)
            return False
        self.book = ReminderBook(store, self._clock)
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="arvex-reminders")
        if self._run_checker:
            self._task = loop.create_task(self._check_loop(), name="arvex-reminders")
            self._task.add_done_callback(_log_failure)
        return True

    def tools(self) -> list[Tool]:
        return [AddReminderTool(self), ListRemindersTool(self), CancelReminderTool(self), SnoozeReminderTool(self)]

    # -- store calls always run on the one worker thread, never on the loop

    async def _db(self, fn, *args):
        assert self._executor is not None
        return await asyncio.get_running_loop().run_in_executor(self._executor, fn, *args)

    async def add(self, text: str, due_at: object, repeat: str) -> tuple[str, bool]:
        assert self.book is not None
        try:
            due = _parse_due(due_at)
            item = await self._db(self.book.add, text, due, repeat)
        except ReminderError as exc:
            return str(exc), False
        except Exception as exc:  # noqa: BLE001 - sqlite3.Error and OSError; never say the text
            log.warning("A reminder could not be saved (%s)", type(exc).__name__)
            return SAID_SAVE_FAILED, False
        now = self.book.now()
        first = _first_one(item.due, now) if item.repeat != "none" else ""
        return f"Done. {spoken_when(item.due, now, item.repeat)}: {_said_text(item.text)}.{first}", True

    async def list_text(self) -> str:
        assert self.book is not None
        try:
            items = await self._db(self.book.pending)
        except Exception as exc:  # noqa: BLE001
            log.warning("Reminders could not be read (%s)", type(exc).__name__)
            return "I couldn't read your reminders."
        if not items:
            return SAID_NONE
        now = self.book.now()
        lines = [f"[id {i.id}] {_said_text(i.text, DIGEST_TEXT)}, {_lower_first(spoken_when(i.due, now, i.repeat))}"
                 for i in items[:MAX_LISTED]]
        more = f"\nand {len(items) - MAX_LISTED} more" if len(items) > MAX_LISTED else ""
        return f"You have {len(items)}:\n" + "\n".join(lines) + more

    async def cancel(self, item_id: int | None) -> tuple[str, bool]:
        assert self.book is not None
        if item_id is None:
            return SAID_NOT_FOUND, False
        try:
            item = await self._db(self.book.cancel, item_id)
        except Exception as exc:  # noqa: BLE001
            log.warning("A reminder could not be cancelled (%s)", type(exc).__name__)
            return "I couldn't cancel that reminder.", False
        if item is None:
            return SAID_NOT_FOUND, False
        text = _said_text(item.text)
        if item.repeat == "none":
            return f"Cancelled: {text}.", True
        kind = {"daily": "daily", "weekly": _DAYS[item.due.weekday()], "weekdays": "weekday"}[item.repeat]
        return f"Cancelled. No more {kind} reminders to {text}.", True

    async def snooze(self, minutes: int, item_id: int | None = None) -> tuple[str, bool]:
        assert self.book is not None
        try:
            items = await self._db(self.book.snooze, minutes, item_id)
        except ReminderError as exc:
            return str(exc), False
        except Exception as exc:  # noqa: BLE001
            log.warning("A reminder could not be snoozed (%s)", type(exc).__name__)
            return "I couldn't snooze that.", False
        if not items:
            return SAID_NOTHING_TO_SNOOZE, False
        at = _clock(items[0].due)
        if len(items) == 1:
            return _sentence(f"Snoozed. I'll remind you again at {at}"), True
        return _sentence(f"Snoozed all {len(items)}. I'll remind you again at {at}"), True

    # -- "snooze" by voice, answered here with no call to Claude

    def match(self, text: str) -> int | None:
        return snooze_minutes(text) if self.book is not None and "snooze" in text.lower() else None

    async def run(self, ctx: SkillContext, request: int) -> str:
        return (await self.snooze(request))[0]

    # -- the checker

    async def tick(self) -> bool:
        """One pass: announce what is due. False when it had to wait for the notifier."""
        notifier = self._ctx.notifier
        if notifier is None or self.book is None:
            return False
        now = self.book.now()
        items = await self._db(self.book.take_due, now)
        on_time = [i for i in items if _lateness(i.due, now) <= LATE]
        missed = [i for i in items if _lateness(i.due, now) > LATE]
        for item in on_time:
            await self._announce(notifier, reminder_line(item))
        if missed:
            await self._announce(notifier, missed_line(missed, now))
        return True

    async def _announce(self, notifier, line: str) -> None:
        try:
            await asyncio.wait_for(notifier.notify(line, Urgency.NORMAL), NOTIFY_TIMEOUT)
        except asyncio.TimeoutError:
            log.warning("The notifier took longer than %.0f s to deliver a reminder", NOTIFY_TIMEOUT)
        except Exception as exc:  # noqa: BLE001 - the row is already moved on; do not stop the checker
            log.warning("A reminder could not be delivered (%s)", type(exc).__name__)

    async def _check_loop(self) -> None:
        while True:
            waited = False
            try:
                waited = not await self.tick()
            except Exception as exc:  # noqa: BLE001 - one bad pass never stops the checker
                log.warning("The reminder check failed (%s)", type(exc).__name__)
            await asyncio.sleep(WAIT_FOR_NOTIFIER if waited else self._interval)
