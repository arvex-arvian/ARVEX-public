"""The final-OK queue (#976): anything the autopilot wants to send, publish or upload waits here for Dilshan.

An autopilot job calls `jobs.ask_ok(kind, summary, ref)`. The first call adds the item and answers False;
nothing goes out. Once Dilshan says yes, the same call answers True, so the job's next run does the step
itself. `money` and `id` items never run: a yes only marks them seen, and Dilshan does them by hand.

- Kept in `data/autopilot/oks.json` (git-ignored), written whole each time (temp file, then replace).
  Jobs save from worker threads while the event loop keeps adding items, so a save holds a lock, writes a
  snapshot and never changes `items` itself: an item added during a save is in the next one, never lost (G#408).
  The design note planned a database table; a file of its own keeps the shared database schema as it was.
- Reminders (Dilshan, 28 Oct): one line for all items ("Two things are waiting for your OK.") every
  REMIND_EVERY until he answers. Any answer (reading the list, yes, drop, "not now") stops the repeats until a
  new item arrives. None in quiet hours (the skill checks), voice at the PC and a push when away, with a phone
  budget of their own (`notifier.notify(..., budget="oks")`) so the repeats are never dropped by the general limit.
- Items expire after EXPIRE_AFTER, with one last reminder in their final day.
- `summary` is a count or a title, never names, addresses or amounts, because it is said aloud and pushed.

Split in #1735: the items, the constants and the read-out lines live in `ok_items.py`, imported back here so
`from arvex.autopilot.oks import X` works.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from .ok_items import (  # noqa: F401
    _NUMBERS,
    APPROVED,
    BY_HAND,
    DROPPED,
    EXPIRE_AFTER,
    EXPIRED,
    KINDS,
    LAST_CALL,
    MAX_ITEMS,
    REMIND_EVERY,
    SUMMARY_CHARS,
    WAITING,
    OkItem,
    _good_items,
    count_words,
    item_line,
    waiting_line,
)

log = logging.getLogger(__name__)


class OkQueue:
    def __init__(self, path: Path, clock: Callable[[], datetime] = datetime.now) -> None:
        self.path = path
        self.clock = clock
        self.items: list[OkItem] = []
        self.last_reminder: datetime | None = None
        self.last_answer: datetime | None = None  # Dilshan last answered; items older than this don't nudge
        self._save_lock = threading.Lock()  # one save at a time, whichever thread runs it

    # -- the file (callers run these in a thread)

    def load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            self.items = _good_items(raw.get("items", []))
            last = raw.get("last_reminder")
            self.last_reminder = datetime.fromisoformat(last) if last else None
            answered = raw.get("last_answer")
            self.last_answer = datetime.fromisoformat(answered) if answered else None
        except FileNotFoundError:
            self.items, self.last_reminder = [], None
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            log.warning("The OK queue could not be read (%s); starting it empty.", type(exc).__name__)
            self.items, self.last_reminder = [], None

    def save(self) -> None:
        with self._save_lock:
            items = list(self.items)  # a snapshot: the loop may add an item while this thread writes
            live = [i for i in items if i.status in (WAITING, APPROVED)]
            if len(items) > MAX_ITEMS:
                done = [i for i in items if i.status not in (WAITING, APPROVED)]
                keep = MAX_ITEMS - len(live)
                items = (done[-keep:] if keep > 0 else []) + live
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(f"{self.path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
            data = {"items": [asdict(i) for i in items],
                    "last_reminder": self.last_reminder.isoformat(timespec="seconds") if self.last_reminder else None,
                    "last_answer": self.last_answer.isoformat(timespec="seconds") if self.last_answer else None}
            tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
            os.replace(tmp, self.path)

    def _trim(self) -> None:
        """Forget the oldest finished items beyond MAX_ITEMS. Called from `ask`, on the event loop, never from a
        save thread, so it can't race an item being added."""
        if len(self.items) <= MAX_ITEMS:
            return
        done = [i for i in self.items if i.status not in (WAITING, APPROVED)]
        drop = {id(i) for i in done[:len(self.items) - MAX_ITEMS]}
        self.items = [i for i in self.items if id(i) not in drop]

    # -- asking

    def ask(self, kind: str, summary: str, ref: str = "") -> bool:
        """Add the item if it isn't there yet. True once Dilshan said yes to it (never for money or id)."""
        if kind not in KINDS:
            raise ValueError(f"unknown OK kind {kind!r}")
        ref = ref or f"{kind}:{summary}"
        found = next((i for i in self.items if i.ref == ref and i.status in (WAITING, APPROVED)), None)
        if found is None:
            summary = " ".join(summary.split())[:SUMMARY_CHARS]
            item = OkItem(max((i.id for i in self.items), default=0) + 1, kind, summary, ref,
                          self.clock().isoformat(timespec="seconds"))
            self.items.append(item)
            self._trim()
            log.info("Autopilot: %s (%s) waits for your OK.", kind, summary)
            return False
        return found.status == APPROVED and kind not in BY_HAND

    def done(self, ref: str) -> None:
        """The job did the approved step: the item leaves the queue."""
        for i in self.items:
            if i.ref == ref and i.status == APPROVED:
                i.status = DROPPED

    # -- Dilshan's answers

    def waiting(self) -> list[OkItem]:
        return sorted((i for i in self.items if i.status == WAITING), key=lambda i: i.created)

    def approve(self, item_id: int) -> OkItem | None:
        return self._set(item_id, APPROVED)

    def drop(self, item_id: int) -> OkItem | None:
        return self._set(item_id, DROPPED)

    def _set(self, item_id: int, status: str) -> OkItem | None:
        item = next((i for i in self.items if i.id == item_id and i.status == WAITING), None)
        if item is not None:
            item.status = status
        return item

    def answered(self) -> None:
        """Dilshan answered (read the list, yes, drop or "not now"): the repeats stop until a new item arrives."""
        self.last_answer = self.clock()

    snooze = answered  # "not now"

    # -- reminders and expiry

    def expire(self) -> list[OkItem]:
        """Waiting items, and approved ones no job picked up, leave after EXPIRE_AFTER."""
        now = self.clock()
        gone = [i for i in self.items if i.status in (WAITING, APPROVED) and now - i.created_at >= EXPIRE_AFTER]
        for i in gone:
            i.status = EXPIRED
        return gone

    def reminder(self) -> str | None:
        """The one reminder line that is due now, or None. Marks it sent."""
        now = self.clock()
        items = self.waiting()
        if not items:
            return None
        final = [i for i in items if not i.last_call and now - i.created_at >= EXPIRE_AFTER - LAST_CALL]
        if final:
            for i in final:
                i.last_call = True
            self.last_reminder = now
            n = len(final)
            return (f"{count_words(n)} thing{'s' if n != 1 else ''} waiting for your OK "
                    f"{'goes' if n == 1 else 'go'} away tomorrow.")
        if self.last_answer is not None and all(i.created_at <= self.last_answer for i in items):
            return None  # he has heard about every waiting item
        if self.last_reminder is not None and now - self.last_reminder < REMIND_EVERY:
            return None
        self.last_reminder = now
        return waiting_line(items)
