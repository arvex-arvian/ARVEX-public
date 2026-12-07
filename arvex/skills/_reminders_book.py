"""Reminders (#90): the book of reminders in the local database (split out in #1746)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta

from ..store import Store
from ._reminders_base import (
    _SECONDS,
    DEFAULT_SNOOZE,
    MAX_SNOOZE,
    MAX_TEXT,
    REPEATS,
    SAID_BAD_REPEAT,
    SAID_NO_TEXT,
    SAID_NOT_FOUND,
    SAID_PAST,
    SAID_SNOOZE_TOO_LONG,
    SAID_TOO_LONG,
    SAID_TOO_MANY,
    SNOOZE_WINDOW,
    Reminder,
    ReminderError,
)
from ._reminders_times import _iso, _strip, next_due

# ---------------------------------------------------------------- the book (sync SQL, one worker thread)


def _row(row) -> Reminder:
    fired = row["last_fired_at"]
    return Reminder(
        id=row["id"], text=row["text"], due=datetime.strptime(row["due_at"], _SECONDS), repeat=row["repeat"],
        status=row["status"], last_fired_at=datetime.strptime(fired, _SECONDS) if fired else None)


class ReminderBook:
    """Reminders in the local database. Call it from one thread at a time (the skill's worker)."""

    def __init__(self, store: Store, now: Callable[[], datetime] = datetime.now) -> None:
        self.store = store
        self._clock = now

    def now(self) -> datetime:
        return _strip(self._clock())

    def _get(self, item_id: int) -> Reminder | None:
        rows = self.store.execute("SELECT * FROM reminders WHERE id = ?", (item_id,))
        return _row(rows[0]) if rows else None

    def _insert(self, text: str, due: datetime, repeat: str) -> Reminder:
        self.store.execute(
            "INSERT INTO reminders (text, due_at, repeat, created_at) VALUES (?, ?, ?, ?)",
            (text, _iso(due), repeat, _iso(self.now())))
        new_id = self.store.execute("SELECT last_insert_rowid() AS id")[0]["id"]
        item = self._get(new_id)
        assert item is not None
        return item

    def add(self, text: str, due_at: datetime, repeat: str = "none") -> Reminder:
        from . import reminders  # read MAX_PENDING there at call time, so a patch on it is seen (#1746)

        text = " ".join(str(text).split())
        if not text:
            raise ReminderError(SAID_NO_TEXT)
        if len(text) > MAX_TEXT:
            raise ReminderError(SAID_TOO_LONG)
        if repeat not in REPEATS:
            raise ReminderError(SAID_BAD_REPEAT)
        due = _strip(due_at)
        if due <= self.now():
            raise ReminderError(SAID_PAST)
        if repeat == "weekdays" and due.weekday() >= 5:
            due += timedelta(days=7 - due.weekday())
        if (self.store.execute("SELECT COUNT(*) AS n FROM reminders WHERE status = 'pending'")[0]["n"]
                >= reminders.MAX_PENDING):
            raise ReminderError(SAID_TOO_MANY)
        return self._insert(text, due, repeat)

    def pending(self) -> list[Reminder]:
        rows = self.store.execute("SELECT * FROM reminders WHERE status = 'pending' ORDER BY due_at, id")
        return [_row(r) for r in rows]

    def cancel(self, item_id: int) -> Reminder | None:
        item = self._get(item_id)
        if item is None or item.status != "pending":
            return None
        self.store.execute("UPDATE reminders SET status = 'cancelled' WHERE id = ?", (item_id,))
        return item

    def take_due(self, now: datetime | None = None) -> list[Reminder]:
        """Everything due by `now`, in one transaction: one-offs become done, repeats move to their next slot.

        What comes back still has the time it was due. The caller announces it afterwards, so a crash in
        between loses one announcement but can never repeat it.
        """
        now = _strip(now) if now is not None else self.now()
        stamp = _iso(now)
        self.store.execute("BEGIN IMMEDIATE")
        try:
            rows = self.store.execute(
                "SELECT * FROM reminders WHERE status = 'pending' AND due_at <= ? ORDER BY due_at, id", (stamp,))
            items = [_row(r) for r in rows]
            for item in items:
                following = next_due(item.due, item.repeat, now)
                if following is None:
                    self.store.execute(
                        "UPDATE reminders SET status = 'done', last_fired_at = ? WHERE id = ?", (stamp, item.id))
                else:
                    self.store.execute(
                        "UPDATE reminders SET due_at = ?, last_fired_at = ? WHERE id = ?",
                        (_iso(following), stamp, item.id))
            self.store.execute("COMMIT")
        except BaseException:
            try:
                self.store.execute("ROLLBACK")
            except Exception:  # noqa: BLE001 - the first error is the one worth raising
                pass
            raise
        return items

    def _last_delivered(self, now: datetime) -> list[Reminder]:
        """The reminders delivered together most recently, if that was within the snooze window."""
        newest = self.store.execute("SELECT MAX(last_fired_at) AS t FROM reminders")[0]["t"]
        if newest is None:
            return []
        fired = datetime.strptime(newest, _SECONDS)
        if now - fired > SNOOZE_WINDOW:
            return []
        rows = self.store.execute("SELECT * FROM reminders WHERE last_fired_at = ? ORDER BY id", (newest,))
        return [_row(r) for r in rows]

    def snooze(self, minutes: int = DEFAULT_SNOOZE, item_id: int | None = None) -> list[Reminder]:
        """Remind again in `minutes`, as new one-off rows (the original, even a repeating one, stays as it is).

        Without an id this is the last delivery (a group snoozes together); with none in the last
        10 minutes it returns an empty list. With an id, that reminder is snoozed whatever its state.
        """
        if not 1 <= minutes <= MAX_SNOOZE:
            raise ReminderError(SAID_SNOOZE_TOO_LONG)
        now = self.now()
        if item_id is None:
            sources = self._last_delivered(now)
        else:
            found = self._get(item_id)
            if found is None or found.status == "cancelled":
                raise ReminderError(SAID_NOT_FOUND)
            sources = [found]
        due = now + timedelta(minutes=minutes)
        return [self._insert(s.text, due, "none") for s in sources]
