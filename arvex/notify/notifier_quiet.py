"""The Notifier's quiet hours: is it quiet now, and releasing what was held once they end."""

from __future__ import annotations

import asyncio
import logging

from .notifier_limits import FAILED, LIMITED, MAX_HELD, MAX_TEXT, RELEASE_CHECK_SECONDS
from .policy import Urgency, in_quiet_hours

log = logging.getLogger("arvex.notify.notifier")  # one logger name for the Notifier, as before the split


class QuietMixin:
    """Part of Notifier: uses its quiet_hours, _wall_clock, held, held_to, send_to, _deliver and _face."""

    def _quiet_now(self) -> bool:
        return in_quiet_hours(self._wall_clock().time(), self.quiet_hours)

    def quiet_now(self) -> bool:
        """Whether it is quiet hours now (ARVEX_QUIET_HOURS)."""
        return self._quiet_now()

    async def release_held(self) -> None:
        """Send everything held as one digest, once quiet hours are over."""
        if self._quiet_now():
            return
        await self._release_held_to()
        if not self.held:
            return
        items = list(self.held)
        self.held.clear()
        text = items[0] if len(items) == 1 else f"{len(items)} held alerts: " + "; ".join(items)
        text = " ".join(text.split())[:MAX_TEXT]
        try:
            ok = await self._deliver(text, Urgency.NORMAL)
        except Exception:
            log.exception("Notification failed")
            ok = False
        if ok:
            await self._face(text, Urgency.NORMAL)  # only once it got through, so a retried digest is one card
        else:  # keep them for the next check instead of losing the digest
            self.held.extendleft(reversed(items))
            while len(self.held) > MAX_HELD:
                self.held.popleft()

    async def _release_held_to(self) -> None:
        """Send messages held by send_to to the channel they were meant for, one by one."""
        for _ in range(len(self.held_to)):
            name, text = self.held_to.popleft()
            result = await self.send_to(name, text)
            if result in (FAILED, LIMITED) and len(self.held_to) < MAX_HELD:
                self.held_to.append((name, text))  # try again at the next check

    async def _release_loop(self) -> None:
        while True:
            await asyncio.sleep(RELEASE_CHECK_SECONDS)
            try:
                await self.release_held()
            except Exception:
                log.exception("Releasing held alerts failed")
