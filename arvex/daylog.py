"""The daily log (#1120): whole turns of the owner's chats, kept on this PC only, and searched locally.

Off until the owner says yes (``meta`` key ``daylog_enabled``; missing means off). Each finished turn is
cleaned first (``clean_turn``): saved passwords, tokens and emails are masked, and a turn that still looks
like it holds a secret is not kept at all. Rows live in the ``daylog`` table of ``data/arvex.db``; search is
SQLite FTS5 (``LIKE`` where FTS5 is missing), with no network and no model call. Nothing here goes to Claude,
the phone or the cloud.

Every database call runs on the memory store's one worker thread, so a voice turn never waits on the disk.
A failure is logged by exception type only, never with chat text.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
from collections.abc import Awaitable, Callable
from typing import TypeVar

# The words, answers, search and deletes moved to daylog_<part>.py in #1728; every name other code imports is
# re-exported here. Search and delete are inherited from _DayLogSearch.
from .daylog_base import (  # noqa: F401
    _META_ENABLED,
    DEFAULT_KEEP_DAYS,
    FALLBACK_DAYS,
    GIST_CHARS,
    MAX_FIELD_CHARS,
    MAX_IN_FLIGHT,
    MAX_KEEP_DAYS,
    MIN_KEEP_DAYS,
    READ_RESULTS,
    SAID_DAYLOG_ALREADY_OFF,
    SAID_DAYLOG_ALREADY_ON,
    SAID_DAYLOG_ASK,
    SAID_DAYLOG_AT_PC,
    SAID_DAYLOG_DECLINED,
    SAID_DAYLOG_EMPTY,
    SAID_DAYLOG_FAILED,
    SAID_DAYLOG_FEW,
    SAID_DAYLOG_FORGOT_DAY,
    SAID_DAYLOG_FUTURE,
    SAID_DAYLOG_MANY,
    SAID_DAYLOG_MANY_PHONE,
    SAID_DAYLOG_NONE_DAY,
    SAID_DAYLOG_NOT_KEPT,
    SAID_DAYLOG_NOTHING_BOTH,
    SAID_DAYLOG_NOTHING_DAY,
    SAID_DAYLOG_NOTHING_TOPIC,
    SAID_DAYLOG_OFF,
    SAID_DAYLOG_ON,
    SAID_DAYLOG_ONE,
    SAID_DAYLOG_UNCLEAR,
    SAID_DAYLOG_WIPE_ASK,
    SAID_DAYLOG_WIPED,
    SAID_DAYLOG_WIPED_STILL_ON,
    SEARCH_LIMIT,
    LogEntry,
    Search,
)
from .daylog_parse import clean_turn, log_command, parse_day, split_search  # noqa: F401
from .daylog_search import _DayLogSearch
from .daylog_speak import gist, keep_days, spoken_day, spoken_on, spoken_results, spoken_time  # noqa: F401
from .store import Store

log = logging.getLogger(__name__)
T = TypeVar("T")


class DayLog(_DayLogSearch):
    """The ``daylog`` table and its switch in ``meta``. ``run`` is the memory store's one worker thread."""

    def __init__(self, store: Store, run: Callable[[Callable[[], T]], Awaitable[T]],
                 keep_days: int = DEFAULT_KEEP_DAYS, clock: Callable[[], dt.datetime] = dt.datetime.now) -> None:  # noqa: F811
        self._store = store
        self._run = run
        self.keep_days = keep_days
        self._clock = clock
        self._fts: bool | None = None
        self._tasks: set[asyncio.Task] = set()
        self.skipped = 0  # turns left out because they looked secret (a count only)

    # --- worker thread only ---

    def _enabled_now(self) -> bool:
        rows = self._store.execute("SELECT value FROM meta WHERE key = ?", (_META_ENABLED,))
        return bool(rows) and rows[0][0] == "1"

    def _has_fts(self) -> bool:
        if self._fts is None:
            self._fts = bool(self._store.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'daylog_fts'"))
        return self._fts

    def _optimize(self) -> None:
        # FTS5 keeps deleted text in its segments until they are merged: merge them so it is really gone.
        if self._has_fts():
            self._store.execute("INSERT INTO daylog_fts (daylog_fts) VALUES ('optimize')")

    @staticmethod
    def _entry(row) -> LogEntry:
        try:
            tools = tuple(str(t) for t in json.loads(row["tools"]))
        except (ValueError, TypeError):
            tools = ()
        return LogEntry(int(row["id"]), row["at"], row["user_text"], row["reply_text"], tools)

    # --- the switch ---

    async def enabled(self) -> bool:
        return await self._run(self._enabled_now)

    async def set_enabled(self, on: bool) -> None:
        await self._run(lambda: self._store.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (_META_ENABLED, "1" if on else "0")))

    async def state(self) -> tuple[bool, int]:
        """(switched on, rows kept), in one worker call."""
        def work() -> tuple[bool, int]:
            return self._enabled_now(), int(self._store.execute("SELECT COUNT(*) FROM daylog")[0][0])

        return await self._run(work)

    async def count(self) -> int:
        return int((await self._run(lambda: self._store.execute("SELECT COUNT(*) FROM daylog")))[0][0])

    # --- writing ---

    def record_soon(self, user_text: str, reply_text: str, tools: list[str] | tuple[str, ...],
                    source: str) -> bool:
        """Queue one finished turn on the worker. Never raises and never waits. True if it was queued.

        The switch is read again on the worker, in the same call as the insert, so a "stop" queued
        before this turn wins."""
        try:
            user = clean_turn(user_text)
            reply = clean_turn(reply_text)
            if user is None or reply is None:
                self.skipped += 1
                log.info("Daily log: left out a turn that looked like it held a secret (%d so far)", self.skipped)
                return False
            if not user.strip():
                return False
            if len(self._tasks) >= MAX_IN_FLIGHT:
                log.warning("Daily log: dropped a turn, the database is busy")
                return False
            now = self._clock().replace(microsecond=0)
            names = json.dumps([str(t)[:60] for t in tools][:20])

            def work() -> None:
                if not self._enabled_now():
                    return
                self._store.execute(
                    "INSERT INTO daylog (at, day, source, user_text, reply_text, tools) VALUES (?, ?, ?, ?, ?, ?)",
                    (now.isoformat(), now.date().isoformat(), source, user, reply, names))

            task = asyncio.get_running_loop().create_task(self._run(work))
            self._tasks.add(task)
            task.add_done_callback(self._written)
            return True
        except Exception as exc:  # includes "no running loop"; never the chat text
            log.warning("Daily log: couldn't queue a turn (%s)", type(exc).__name__)
            return False

    def _written(self, task: asyncio.Task) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            log.warning("Daily log: couldn't save a turn (%s)", type(task.exception()).__name__)

    async def drain(self) -> None:
        """Wait for queued writes (shutdown and tests)."""
        if self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)
