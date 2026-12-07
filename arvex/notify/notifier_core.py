"""The Notifier: picks channels, holds alerts in quiet hours, and rate-limits the phone."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable
from datetime import datetime
from datetime import time as dtime

from .channels_local import Channel
from .notifier_limits import (
    DRY_RUN,
    EMPTY,
    FAILED,
    HELD,
    LIMITED,
    MAX_HELD,
    MAX_TEXT,
    MESSAGE_PER_HOUR,
    NOT_CONFIGURED,
    SENT,
    TELEGRAM_PER_HOUR,
    URGENT_PER_HOUR,
)
from .notifier_quiet import QuietMixin
from .notifier_routing import RoutingMixin
from .notifier_urgent import UrgentMixin
from .policy import RateLimiter, Urgency

log = logging.getLogger("arvex.notify.notifier")  # one logger name for the Notifier, as before the split


class Notifier(QuietMixin, RoutingMixin, UrgentMixin):
    def __init__(
        self,
        channels: list[Channel],
        quiet_hours: tuple[dtime, dtime] | None = None,
        presence: Callable[[], float | None] = lambda: None,
        presence_window: float = 300.0,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], datetime] = datetime.now,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        epoch: Callable[[], float] = time.time,
    ) -> None:
        self.channels = {c.name: c for c in channels}
        self.quiet_hours = quiet_hours
        self._presence = presence
        self._presence_window = presence_window
        self._wall_clock = wall_clock
        self._limits = {"telegram": RateLimiter(TELEGRAM_PER_HOUR, clock=clock),
                        "push": RateLimiter(TELEGRAM_PER_HOUR, clock=clock),
                        "ntfy": RateLimiter(URGENT_PER_HOUR, clock=clock),
                        "ntfy-message": RateLimiter(MESSAGE_PER_HOUR, clock=clock)}
        self._warned: dict[str, float] = {}
        self._clock = clock
        self._sleep = sleep
        self._epoch = epoch
        self._urgent: asyncio.Task | None = None
        self.held: deque[str] = deque()
        self.held_to: deque[tuple[str, str]] = deque()  # (channel, text) from send_to, never spoken
        self._task: asyncio.Task | None = None

    def _at_pc(self) -> bool:
        seconds = self._presence()
        return seconds is not None and seconds < self._presence_window

    async def notify(self, text: str, urgency: Urgency = Urgency.NORMAL, budget: str | None = None) -> None:
        """Deliver (or hold) one alert. Never raises. `budget` names a BUDGET_PER_HOUR limit to use on the
        phone channels instead of the shared one (normal urgency only)."""
        try:
            text = " ".join(str(text).split())[:MAX_TEXT]
            if not text:
                return
            if urgency is Urgency.NORMAL and self._quiet_now():
                if len(self.held) >= MAX_HELD:
                    self.held.popleft()
                    log.warning("Too many held alerts; dropped the oldest.")
                self.held.append(text)
                log.info("Quiet hours: alert held until they end.")
                return
            await self._face(text, urgency)
            await self._deliver(text, urgency, budget if urgency is Urgency.NORMAL else None)
        except Exception:
            log.exception("Notification failed")

    async def send_to(self, name: str, text: str) -> str:
        """Send to one named channel, still honouring quiet hours and that channel's hourly limit.

        Returns SENT, DRY_RUN, HELD, LIMITED, NOT_CONFIGURED, FAILED or EMPTY. Never raises.
        """
        try:
            text = " ".join(str(text).split())[:MAX_TEXT]
            if not text:
                return EMPTY
            channel = self.channels.get(name) if name != "face" else None  # "message me" never goes to the TV
            if channel is None or not channel.configured:
                return NOT_CONFIGURED
            if self._quiet_now():
                if len(self.held_to) >= MAX_HELD:
                    self.held_to.popleft()
                    log.warning("Too many held messages; dropped the oldest.")
                self.held_to.append((name, text))
                log.info("Quiet hours: message held until they end.")
                return HELD
            key = "ntfy-message" if name == "ntfy" else name  # send_to is never an urgent alert
            limiter = self._limits.get(key)
            if limiter is not None and not limiter.check():
                self._warn_once(key)
                return LIMITED
            if not await channel.send(text, Urgency.NORMAL):
                return FAILED
            if getattr(channel, "dry_run", False):
                return DRY_RUN
            if limiter is not None:
                limiter.record()
            return SENT
        except Exception:
            log.exception("Notification failed")
            return FAILED

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._release_loop(), name="arvex-notify")

    async def close(self) -> None:
        self.cancel_urgent("shutdown")
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        for channel in self.channels.values():
            closer = getattr(channel, "close", None)
            if closer is not None:
                with contextlib.suppress(Exception):
                    await closer()
