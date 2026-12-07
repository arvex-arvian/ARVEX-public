"""Reminders (#90): the settings, the sentences ARVEX says and the Reminder type (split out in #1746)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

REPEATS = ("none", "daily", "weekly", "weekdays")
CHECK_SECONDS = 15.0  # how often due reminders are looked for
WAIT_FOR_NOTIFIER = 1.0  # retry sooner while the notifier is not built yet (it is set after the skills load)
LATE = timedelta(minutes=5)  # later than this and a reminder counts as missed
SNOOZE_WINDOW = timedelta(minutes=10)  # "snooze" works for this long after a delivery
DEFAULT_SNOOZE = 10  # minutes
MAX_SNOOZE = 7 * 24 * 60  # minutes
NOTIFY_TIMEOUT = 60.0
MAX_TEXT = 200
MAX_PENDING = 200
MAX_LISTED = 20
DIGEST_TEXT = 60
DIGEST_COUNT = 5

SAID_PAST = "That time has already passed, so I haven't set it."
SAID_NO_TEXT = "What should I remind you about?"
SAID_TOO_LONG = "That's too long for a reminder."
SAID_TOO_MANY = "You have too many reminders already. Cancel one first."
SAID_SAVE_FAILED = "I couldn't save that reminder."
SAID_BAD_TIME = "I didn't catch what time that was, so I haven't set it."
SAID_BAD_REPEAT = "I can only repeat daily, weekly or on weekdays for now."
SAID_NOT_FOUND = "I can't find a reminder like that."
SAID_NOTHING_TO_SNOOZE = "There's nothing to snooze."
SAID_SNOOZE_TOO_LONG = "That's too long to snooze."
SAID_NONE = "You have no reminders."

_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December")
_SECONDS = "%Y-%m-%dT%H:%M:%S"


class ReminderError(Exception):
    """A request that was refused. The message is the sentence ARVEX says."""


@dataclass(frozen=True)
class Reminder:
    id: int
    text: str
    due: datetime
    repeat: str
    status: str = "pending"
    last_fired_at: datetime | None = None
