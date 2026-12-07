"""Pure notification rules: no I/O and no clock calls, so tests can read and drive them."""

from __future__ import annotations

import logging
import re
import time as _time
from collections import deque
from collections.abc import Callable
from datetime import time
from enum import Enum

log = logging.getLogger(__name__)


class Urgency(Enum):
    NORMAL = "normal"
    URGENT = "urgent"


_RANGE = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*$")


def parse_quiet_hours(value: str, warn: Callable[..., None] = log.warning) -> tuple[time, time] | None:
    """Parse "22:00-07:00". Empty or invalid means no quiet hours (invalid warns, never raises)."""
    if not value or not value.strip():
        return None
    match = _RANGE.match(value)
    if match:
        h1, m1, h2, m2 = (int(g) for g in match.groups())
        if h1 < 24 and h2 < 24 and m1 < 60 and m2 < 60 and (h1, m1) != (h2, m2):
            return time(h1, m1), time(h2, m2)
    warn("ARVEX_QUIET_HOURS should look like 22:00-07:00; quiet hours are off.")
    return None


def in_quiet_hours(now: time, window: tuple[time, time] | None) -> bool:
    """True inside the window. A start later than the end wraps past midnight."""
    if window is None:
        return False
    start, end = window
    if start < end:
        return start <= now < end
    return now >= start or now < end


def choose_channels(at_pc: bool, urgency: Urgency) -> list[str]:
    """Channel names to try, in order. Spoken, desktop toast and face message are a fallback chain.

    The phone channels each send.
    """
    if at_pc:
        return ["spoken", "desktop", "toast"]
    if urgency is Urgency.URGENT:
        return ["ntfy", "telegram"]
    return ["telegram"]


class RateLimiter:
    """At most `limit` hits in any rolling `window` seconds."""

    def __init__(self, limit: int, window: float = 3600.0, clock: Callable[[], float] = _time.monotonic) -> None:
        self.limit = limit
        self.window = window
        self._clock = clock
        self._hits: deque[float] = deque()

    def check(self) -> bool:
        """True if one more hit fits. Does not count it; call record() once the send worked."""
        now = self._clock()
        while self._hits and now - self._hits[0] >= self.window:
            self._hits.popleft()
        return len(self._hits) < self.limit

    def record(self) -> None:
        self._hits.append(self._clock())

    def allow(self) -> bool:
        if not self.check():
            return False
        self.record()
        return True
