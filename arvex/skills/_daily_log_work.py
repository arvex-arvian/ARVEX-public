"""The daily log skill's background housekeeping and search (moved out of `daily_log.py`, #1751)."""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from collections.abc import Callable

from ..daylog import SAID_DAYLOG_FUTURE, SAID_DAYLOG_NOT_KEPT, DayLog, parse_day, spoken_results
from . import SkillContext

log = logging.getLogger("arvex.skills.daily_log")


class DailyLogWork:
    """The parts of `DailyLogSkill` that run in the background or read the log back."""

    log: DayLog | None
    ctx: SkillContext | None
    _today: Callable[[], dt.date]
    _day_seconds: float
    _enabled: bool | None
    _rows: int
    _task: asyncio.Task | None

    def _start(self) -> None:
        if self._task is not None or self.log is None:
            return
        try:
            self._task = asyncio.get_running_loop().create_task(self._housekeeping())
        except RuntimeError:  # no loop yet: the first turn starts it
            return
        self._task.add_done_callback(_log_failure)

    async def _housekeeping(self) -> None:
        """Read the switch, then delete rows past `keep_days` now and once a day. A failure waits for the next day."""
        assert self.log is not None
        while True:
            try:
                if self._enabled is None:
                    self._enabled, self._rows = await self.log.state()
                gone = await self.log.expire(self._today())
                if gone:
                    self._rows = max(0, self._rows - gone)
                    log.info("Daily log: deleted %d entries older than %d days", gone, self.log.keep_days)
            except Exception as exc:  # never the chat text
                log.warning("Daily log: housekeeping failed (%s)", type(exc).__name__)
            await asyncio.sleep(self._day_seconds)

    async def close(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
        if self.log is not None:
            await self.log.drain()

    async def _search(self, ctx: SkillContext, search) -> str:
        daylog = self.log
        assert daylog is not None
        enabled, rows = await daylog.state()
        self._enabled, self._rows = enabled, rows
        if not enabled and rows == 0:
            return SAID_DAYLOG_NOT_KEPT
        today = self._today()
        day = parse_day(search.day_text, today) if search.day_text else None
        if day is not None and day > today:
            return SAID_DAYLOG_FUTURE
        entries, total = await daylog.search(search.topic, day)
        phone = bool(getattr(ctx.assistant, "current_turn", ""))
        said = spoken_results(entries, total, today, search, day, phone=phone)
        hub = ctx.hub
        if hub is not None:
            hub.daylog_last = [e.public() for e in entries]  # the page GETs these; they never go over the socket
            await hub.broadcast({"type": "panel", "name": "memory", "open": True, "view": "log"})
        return said

    def _forgotten(self, gone: int) -> None:
        self._rows = max(0, self._rows - gone)
        hub = self.ctx.hub if self.ctx is not None else None
        if hub is not None:
            hub.daylog_last = None  # the page must not show what was just deleted


def _log_failure(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.warning("Daily log: background task stopped (%s)", type(task.exception()).__name__)
