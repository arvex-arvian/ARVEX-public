"""The Notifier's urgent alerts: ntfy then Telegram, repeated until acknowledged, Dilshan is back, or cancelled."""

from __future__ import annotations

import asyncio
import logging
import secrets

from .notifier_limits import ACK_LOOKBACK_SECONDS, URGENT_MAX_SENDS, URGENT_REPEAT_SECONDS
from .policy import Urgency

log = logging.getLogger("arvex.notify.notifier")  # one logger name for the Notifier, as before the split


class UrgentMixin:
    """Part of Notifier: uses its channels, _limits, _urgent, _presence, _clock, _epoch, _sleep, _try and _warn_once."""

    @property
    def urgent_active(self) -> bool:
        return self._urgent is not None and not self._urgent.done()

    def cancel_urgent(self, reason: str = "voice") -> bool:
        """Stop the repeating urgent alert. True if one was running. Sync, so a skill can call it."""
        task, self._urgent = self._urgent, None
        if task is None or task.done():
            return False
        task.cancel()
        log.info("Urgent alert repeats stopped (%s).", reason)
        return True

    async def _send_urgent(self, text: str) -> bool:
        """ntfy, then Telegram. If ntfy went out it repeats until acknowledged; the whole alert is one rate hit."""
        ntfy = self.channels.get("ntfy")
        limiter = self._limits.get("ntfy")
        started = self._clock()
        epoch = int(self._epoch())
        alert_id = secrets.token_hex(4)  # the Got it button posts this id, so an old tap can't cancel a new alert
        ntfy_ok = False
        if ntfy is not None and ntfy.configured:
            if limiter is not None and not limiter.check():
                self._warn_once("ntfy")
            elif hasattr(ntfy, "acknowledged"):
                ntfy_ok = await ntfy.send(text, Urgency.URGENT, alert_id=alert_id, attempt=1, total=URGENT_MAX_SENDS)
            else:
                ntfy_ok = await ntfy.send(text, Urgency.URGENT)
            if ntfy_ok:
                if limiter is not None:
                    limiter.record()  # the repeats are not counted
            elif limiter is None or limiter.check():
                log.info("Channel ntfy did not deliver.")
        telegram_ok = await self._try(["telegram"], text, Urgency.URGENT, first_only=False)
        if ntfy_ok and hasattr(ntfy, "acknowledged") and URGENT_MAX_SENDS > 1:
            self.cancel_urgent("replaced")  # only a new alert that really went out replaces the old loop
            task = asyncio.create_task(self._repeat(ntfy, text, alert_id, started, epoch), name="arvex-urgent")
            task.add_done_callback(self._urgent_done)
            self._urgent = task
        return ntfy_ok or telegram_ok

    def _urgent_done(self, task: asyncio.Task) -> None:
        if self._urgent is task:
            self._urgent = None
        if not task.cancelled() and task.exception() is not None:
            log.error("Urgent alert repeat task failed: %s", type(task.exception()).__name__)

    def _present_since(self, started: float) -> bool:
        """True if Dilshan has been at the PC since the alert went out (a locked screen is never present)."""
        seconds = self._presence()
        return seconds is not None and seconds < self._clock() - started

    async def _repeat(self, ntfy, text: str, alert_id: str, started: float, epoch: int) -> None:
        reason = "max"
        try:
            for attempt in range(2, URGENT_MAX_SENDS + 1):
                await self._sleep(URGENT_REPEAT_SECONDS)
                try:
                    if self._present_since(started):
                        reason = "present"
                        return
                except Exception as exc:
                    log.warning("Presence check failed: %s", type(exc).__name__)
                try:
                    if await ntfy.acknowledged(alert_id, epoch - ACK_LOOKBACK_SECONDS):
                        reason = "acked"
                        return
                except Exception as exc:
                    log.warning("ntfy poll failed: %s", type(exc).__name__)
                try:
                    await ntfy.send(text, Urgency.URGENT, alert_id=alert_id, attempt=attempt, total=URGENT_MAX_SENDS)
                except Exception as exc:
                    log.warning("ntfy repeat failed: %s", type(exc).__name__)
        except asyncio.CancelledError:
            reason = "cancelled"
            raise
        finally:
            log.info("Urgent alert repeats ended (%s).", reason)
