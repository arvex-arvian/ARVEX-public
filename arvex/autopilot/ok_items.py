"""The final-OK queue's items and how they are read out (#976).

Moved out of `oks.py` (#1735); `from arvex.autopilot.oks import OkItem` still works.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

log = logging.getLogger(__name__)

KINDS = ("publish", "upload", "send", "money", "id")
BY_HAND = ("money", "id")  # never run by ARVEX, whatever Dilshan says
WAITING, APPROVED, DROPPED, EXPIRED = "waiting", "approved", "dropped", "expired"
REMIND_EVERY = timedelta(minutes=5)
EXPIRE_AFTER = timedelta(days=7)
LAST_CALL = timedelta(days=1)
MAX_ITEMS = 100  # finished items beyond this are forgotten, oldest first
SUMMARY_CHARS = 80
_NUMBERS = ("No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten")


@dataclass
class OkItem:
    id: int
    kind: str
    summary: str
    ref: str
    created: str
    status: str = WAITING
    last_call: bool = False  # the final-day reminder went out

    @property
    def created_at(self) -> datetime:
        return datetime.fromisoformat(self.created)


def count_words(n: int) -> str:
    return _NUMBERS[n] if n < len(_NUMBERS) else str(n)


def _good_items(raw) -> list[OkItem]:
    """The items that read cleanly. One with a broken field (a "created" that isn't a date, a missing key) is
    skipped with a log line, so it can't stop the reminders for all the others (G#411)."""
    items: list[OkItem] = []
    for n, entry in enumerate(raw if isinstance(raw, list) else []):
        try:
            item = OkItem(**entry)
            created = item.created_at  # raises on a bad date now, not later in a reminder
            if created.tzinfo is not None:  # hand-edited with a zone: local clock time, like every other item
                item.created = created.astimezone().replace(tzinfo=None).isoformat(timespec="seconds")
            if not isinstance(item.id, int) or not isinstance(item.status, str):
                raise TypeError("bad id or status")
        except (TypeError, ValueError) as exc:
            log.warning("The OK queue skipped item %d: it couldn't be read (%s).", n + 1, type(exc).__name__)
            continue
        items.append(item)
    return items


def waiting_line(items: list[OkItem]) -> str:
    n = len(items)
    if n == 0:
        return "Nothing is waiting for your OK."
    return f"{count_words(n)} thing{'s are' if n != 1 else ' is'} waiting for your OK."


def item_line(item: OkItem) -> str:
    """How one item is read out: "send: 2 buyer reply drafts"."""
    if item.kind in BY_HAND:
        return f"{item.summary}, which you do by hand"
    return f"{item.kind} {item.summary}"
