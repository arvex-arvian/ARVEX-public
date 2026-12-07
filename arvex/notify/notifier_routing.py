"""The Notifier's routing: the TV card, the channel order at and away from the PC, and the hourly limits."""

from __future__ import annotations

import logging

from .notifier_limits import BUDGET_PER_HOUR
from .policy import RateLimiter, Urgency, choose_channels

log = logging.getLogger("arvex.notify.notifier")  # one logger name for the Notifier, as before the split


class RoutingMixin:
    """Part of Notifier: uses its channels, _limits, _warned, _clock and _at_pc."""

    async def _face(self, text: str, urgency: Urgency) -> None:
        """The alert card on the TV (#84): extra, beside the routing below. It never counts as delivered."""
        channel = self.channels.get("face")
        if channel is None:
            return
        try:
            await channel.send(text, urgency)
        except Exception as exc:
            log.warning("Alert on the TV failed: %s", type(exc).__name__)

    async def _deliver(self, text: str, urgency: Urgency, budget: str | None = None) -> bool:
        at_pc = self._at_pc()
        if at_pc:
            if await self._try(choose_channels(True, urgency), text, urgency, first_only=True, budget=budget):
                return True
            log.info("Nothing delivered at the PC; trying the phone channels.")
        if budget in BUDGET_PER_HOUR and urgency is not Urgency.URGENT:
            # A budgeted nudge (the final OKs) goes to ntfy first, as Dilshan asked, then Web Push, then Telegram.
            delivered = await self._try(["ntfy", "push", "telegram"], text, urgency, first_only=True, budget=budget)
        else:
            # Web Push goes first (#112). Normal alerts stop there if it got through; urgent ones still run the
            # ntfy repeats, because a push has no "Got it" and is never repeated.
            pushed = await self._try(["push"], text, urgency, first_only=True, budget=budget)
            if urgency is Urgency.URGENT:
                delivered = await self._send_urgent(text) or pushed
            elif pushed:
                delivered = True
            else:
                delivered = await self._try(choose_channels(False, urgency), text, urgency, first_only=False)
        if not delivered and not at_pc:
            log.info("No phone channel delivered; leaving the alert on the PC screen.")
            delivered = await self._try(["desktop", "toast"], text, urgency, first_only=True)
        if not delivered:
            log.warning("No channel delivered an alert.")
        return delivered

    async def _try(self, names: list[str], text: str, urgency: Urgency, first_only: bool,
                   budget: str | None = None) -> bool:
        delivered = False
        for name in names:
            channel = self.channels.get(name)
            if channel is None or not channel.configured:
                continue
            limiter = self._limits.get(name)
            if limiter is not None and budget in BUDGET_PER_HOUR:
                # Its own hourly count per channel, so these neither use up nor wait behind the shared one.
                key = f"{name}-{budget}"
                if key not in self._limits:
                    self._limits[key] = RateLimiter(BUDGET_PER_HOUR[budget], clock=self._clock)
                limiter, name_key = self._limits[key], key
            else:
                name_key = name
            if limiter is not None and not limiter.check():
                self._warn_once(name_key)
                continue
            if await channel.send(text, urgency):
                if limiter is not None:
                    limiter.record()  # only a send that worked counts against the hour
                delivered = True
                if first_only:
                    break  # spoken, desktop or face: stop at the first that works
            else:
                log.info("Channel %s did not deliver.", name)
        return delivered

    def _warn_once(self, name: str) -> None:
        now = self._clock()
        if name not in self._warned or now - self._warned[name] >= 3600.0:
            self._warned[name] = now
            log.warning("%s alert limit reached for this hour; dropping alerts.", name)
