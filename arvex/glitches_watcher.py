"""The glitch watcher's background thread: queue -> Rules -> GlitchLog (#921). Moved out of `glitches.py` (#1730)."""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING

from .glitches_rules import _SKIP, LOST_SOUND, Event, Rules, _now, safe_template

if TYPE_CHECKING:
    from .glitches import GlitchLog

log = logging.getLogger("arvex.glitches")  # the name its lines had before the split: GlitchHandler skips them

TICK = 2.0
QUEUE_MAX = 1000
_STOP = ("stop",)


class Watcher:
    """The background thread: queue -> Rules -> GlitchLog. A failure logs once and the watcher carries on."""

    def __init__(self, glitch_log: GlitchLog | None = None, rules: Rules | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        from .glitches import GlitchHandler, GlitchLog  # here, not at the top: glitches.py imports this module

        self.log = glitch_log or GlitchLog()
        self.rules = rules or Rules()
        self.clock = clock
        self.queue: queue.Queue = queue.Queue(QUEUE_MAX)
        self.handler = GlitchHandler(self._put)
        self.failed_at: datetime | None = None
        self.lost = 0  # events dropped because the queue was full
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _put(self, item: tuple) -> None:
        try:
            self.queue.put_nowait(item)
        except queue.Full:
            self.lost += 1

    def on_message(self, message: dict) -> None:
        """hub.watch: the face states."""
        if message.get("type") == "state":
            self._put(("state", time.monotonic(), str(message.get("state", ""))))

    def event(self, item: tuple) -> Event | None:
        """One queued item as an Event: the record's own template and numbers, never its formatted text."""
        if item[0] == "state":
            return Event(item[1], "state", item[2])
        _, t, level, name, msg, args = item
        if msg.startswith(LOST_SOUND):  # its own kind, not a plain warning
            return Event(t, "log", LOST_SOUND)
        if level < logging.WARNING:  # one of the lines the rules read
            return Event(t, "log", msg, tuple(args) if isinstance(args, tuple) else ())
        try:
            text = msg % args if args else msg
        except (TypeError, ValueError, KeyError):
            text = msg
        if _SKIP.search(text):  # library noise, matched on the whole line as the feed does
            return None
        return Event(t, "log", "error" if level >= logging.ERROR else "warning", (name, safe_template(msg)))

    def handle(self, item: tuple | None) -> None:
        """Run one queued item (None: a tick) through the rules and write what they find."""
        try:
            ev = Event(self.clock(), "tick") if item is None else self.event(item)
            if ev is None:
                return
            for g in self.rules.feed(ev):
                self.log.append(g)
        except Exception as exc:  # noqa: BLE001  the watcher never takes ARVEX down
            if self.failed_at is None:
                self.failed_at = _now()
                log.warning("The glitch watcher failed (%s); it carries on, but may miss some", type(exc).__name__)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                item = self.queue.get(timeout=TICK)
            except queue.Empty:
                item = None
            if item == _STOP:
                return
            self.handle(item)

    def start(self, hub=None, root: logging.Logger | None = None) -> Watcher:
        (root or logging.getLogger()).addHandler(self.handler)
        if hub is not None:
            hub.watch(self.on_message)
        self._thread = threading.Thread(target=self._run, name="glitch-watcher", daemon=True)
        self._thread.start()
        return self

    def stop(self, root: logging.Logger | None = None) -> None:
        """Before the server closes on quit, so shutting down never counts as the face closing."""
        (root or logging.getLogger()).removeHandler(self.handler)
        self._stop.set()
        self._put(_STOP)  # wakes the thread now rather than at its next tick
        if self._thread is not None:
            self._thread.join(timeout=TICK + 1)
