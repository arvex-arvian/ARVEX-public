"""Timers (#92): the background checker that announces what is due, as methods TimerSkill inherits.

Split out of timers.py (#1746). TimerSkill itself stays in timers.py so the loader finds it; it owns the state
these methods read (`items`, `_clock`, `_ctx`, `_task`, `_interval`) and `_send`.
"""

from __future__ import annotations

import asyncio
import logging

from ..notify.policy import Urgency
from ._timers_words import NOTIFY_TIMEOUT, Item, done_line

log = logging.getLogger(f"{__package__}.timers")  # the same logger as before the split


class _TimerChecker:
    # -- the checker

    def _ensure_checker(self) -> None:
        if self._task is not None and not self._task.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # no loop (a test calling tick() itself)
        self._task = loop.create_task(self._check_loop(), name="arvex-timers")
        self._task.add_done_callback(_log_failure)

    async def tick(self) -> int:
        """One pass: announce what is due. Returns how many fired."""
        notifier = self._ctx.notifier
        if notifier is None:
            return 0  # not built yet; wait rather than lose the announcement
        now = self._clock()
        due = sorted((i for i in self.items if i.ends <= now), key=lambda i: i.ends)
        if not due:
            return 0
        self.items = [i for i in self.items if i not in due]  # removed first: it can only fire once
        await self._send()
        await asyncio.gather(*(self._announce(notifier, item) for item in due))  # a slow one delays no other
        return len(due)

    async def _announce(self, notifier, item: Item) -> None:
        # URGENT for timers too: NORMAL alerts are held in quiet hours, and a timer must still ring.
        try:
            await asyncio.wait_for(notifier.notify(done_line(item), Urgency.URGENT), NOTIFY_TIMEOUT)
        except asyncio.TimeoutError:
            log.warning("The notifier took longer than %.0f s to deliver a %s", NOTIFY_TIMEOUT, item.kind)
        except Exception as exc:  # noqa: BLE001 - the item is gone already
            log.warning("A %s could not be announced (%s)", item.kind, type(exc).__name__)

    async def _check_loop(self) -> None:
        while self.items:
            try:
                await self.tick()
            except Exception as exc:  # noqa: BLE001 - one bad pass never stops the checker
                log.warning("The timer check failed (%s)", type(exc).__name__)
            await asyncio.sleep(self._interval)


def _log_failure(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.error("The timer checker stopped", exc_info=task.exception())
