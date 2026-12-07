"""The Notifier: picks channels, holds alerts in quiet hours, and rate-limits the phone.

Import-only shim (#1741): the class is in `notifier_core.py`, split by concern into `notifier_quiet.py`,
`notifier_routing.py` and `notifier_urgent.py`; its numbers and results are in `notifier_limits.py`.
"""

from __future__ import annotations

from .channels_local import Channel
from .notifier_core import Notifier, log
from .notifier_limits import (
    ACK_LOOKBACK_SECONDS,
    BUDGET_PER_HOUR,
    DRY_RUN,
    EMPTY,
    FAILED,
    HELD,
    LIMITED,
    MAX_HELD,
    MAX_TEXT,
    MESSAGE_PER_HOUR,
    NOT_CONFIGURED,
    RELEASE_CHECK_SECONDS,
    SENT,
    TELEGRAM_PER_HOUR,
    URGENT_MAX_SENDS,
    URGENT_PER_HOUR,
    URGENT_REPEAT_SECONDS,
)
from .policy import RateLimiter, Urgency, choose_channels, in_quiet_hours

__all__ = [
    "ACK_LOOKBACK_SECONDS", "BUDGET_PER_HOUR", "DRY_RUN", "EMPTY", "FAILED", "HELD", "LIMITED", "MAX_HELD",
    "MAX_TEXT", "MESSAGE_PER_HOUR", "NOT_CONFIGURED", "RELEASE_CHECK_SECONDS", "SENT", "TELEGRAM_PER_HOUR",
    "URGENT_MAX_SENDS", "URGENT_PER_HOUR", "URGENT_REPEAT_SECONDS", "Channel", "Notifier", "RateLimiter",
    "Urgency", "choose_channels", "in_quiet_hours", "log",
]
