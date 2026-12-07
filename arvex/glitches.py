"""ARVEX watches its own events and lists its glitches (#921) in `data/glitches.jsonl`.

Two taps feed one queue: a `logging.Handler` on the root logger (the turn timing, barge-in, heard check, face,
phone and recorder lines ARVEX already writes, plus every warning and error) and `hub.watch` for the face
states. Both only enqueue. One daemon thread runs the pure `Rules`, sends itself a tick every 2 s so timed rules
fire without another log line, and appends each glitch to the file. Nothing here touches the network.

The thresholds and the known-noise list are the ones `scripts/bug_watch_feed.py` uses on the log file for HQ;
a test keeps the two equal. The file holds only times, levels, logger names and log templates cut at their
first colon, never what Dilshan said or ARVEX's reply.

Split into small modules (#1730): the rules, the lines they read and the file's row reader in `glitches_rules.py`,
the thread in `glitches_watcher.py`. Every name that moved is imported back here, so `from arvex.glitches import X`
works.
"""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

from .config import PROJECT_ROOT, _env_bool
from .glitches_rules import (  # noqa: F401
    _PREFIXES,
    _SKIP,
    BARGE_LEVEL,
    BARGE_START,
    DETAIL_KEEP,
    ECHO_RATIO,
    EXPECTED_CLOSE,
    FACE_BACK,
    FACE_GONE,
    FACE_GRACE,
    GOING_TO_SLEEP,
    HEARD_ANSWERED,
    HEARD_ASKED,
    HEARD_CORRECTED,
    LOST_SOUND,
    OLD_WINDOWS,
    PHONE_GONE,
    REPEAT_WINDOW,
    SCREENS_COMMAND,
    SLEEP_COMMAND,
    SLOW_TEXT,
    SLOW_VOICE,
    SPOKEN_TURN,
    TURN_TIMING,
    WAIT_REPLY,
    Event,
    Glitch,
    Rules,
    _now,
    _read_rows,
    _seconds,
    parse_at,
    safe_template,
)
from .glitches_watcher import _STOP, QUEUE_MAX, TICK, Watcher  # noqa: F401

log = logging.getLogger(__name__)

DEFAULT_PATH = PROJECT_ROOT / "data" / "glitches.jsonl"  # data/ is git-ignored
KEEP_DAYS, KEEP_LINES, DAY_LINES = 7, 2000, 300

FLOOD = "flood"  # the one line written once a day reaches DAY_LINES


class GlitchLog:
    """`data/glitches.jsonl`: one `{at, kind, detail}` per line, the last 7 days and at most 2,000 lines."""

    def __init__(self, path: Path | None = None, keep_days: int = KEEP_DAYS, keep_lines: int = KEEP_LINES,
                 day_lines: int = DAY_LINES) -> None:
        self.path = path if path is not None else DEFAULT_PATH
        self.keep_days, self.keep_lines, self.day_lines = keep_days, keep_lines, day_lines
        self._day: date | None = None
        self._today = 0  # lines written today, flood line included
        self.dropped = 0  # glitches past the day's cap, counted only here

    def _trim(self, today: date) -> None:
        rows = _read_rows(self.path)
        oldest = today - timedelta(days=self.keep_days - 1)
        kept = [r for r in rows if parse_at(r["at"]).date() >= oldest][-self.keep_lines:]
        self._day, self.dropped = today, 0
        self._today = sum(1 for r in kept if parse_at(r["at"]).date() == today)
        if len(kept) != len(rows):
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in kept), encoding="utf-8")
            for _ in range(10):  # an open /bugs read can hold the file; Windows then refuses the swap
                try:
                    os.replace(tmp, self.path)
                    return
                except PermissionError:
                    time.sleep(0.05)
            os.replace(tmp, self.path)

    def append(self, g: Glitch) -> bool:
        """Write one glitch. False when the day's cap held it back. Disk errors raise."""
        when = parse_at(g.at)
        day = when.date() if when is not None else date.today()
        if self._day != day:
            self._trim(day)
        if self._today > self.day_lines:
            self.dropped += 1
            return False
        if self._today == self.day_lines:
            g = Glitch(g.at, FLOOD, {"limit": self.day_lines})
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(g.line() + "\n")
        self._today += 1
        return g.kind != FLOOD

    def day(self, d: date) -> list[Glitch]:
        """That day's glitches (local time), newest first."""
        out = []
        for r in _read_rows(self.path):
            if parse_at(r["at"]).date() == d:
                detail = r.get("detail")
                out.append(Glitch(str(r["at"]), r["kind"], detail if isinstance(detail, dict) else {}))
        out.sort(key=lambda g: parse_at(g.at), reverse=True)
        return out


class GlitchHandler(logging.Handler):
    """Hands the records the rules read to the watcher's queue. Only enqueues: safe on any thread."""

    def __init__(self, put: Callable[[tuple], None]) -> None:
        super().__init__(logging.DEBUG)
        self._put = put

    def emit(self, record: logging.LogRecord) -> None:
        try:
            if record.name == __name__ or record.name.startswith(__name__ + "."):
                return  # the watcher's own lines never feed it
            # A logged exception object (not a template) may hold anything, so only its type is kept.
            msg = record.msg if isinstance(record.msg, str) else f"({type(record.msg).__name__})"
            if record.levelno >= logging.WARNING or msg.startswith(_PREFIXES):
                self._put(("log", time.monotonic(), record.levelno, record.name, msg, record.args))
        except Exception:  # noqa: BLE001  a log call must never fail because of the watcher
            pass


_current: Watcher | None = None


def enabled() -> bool:
    return _env_bool("ARVEX_GLITCHES", True)


def current() -> Watcher | None:
    """The running watcher, or None when it is off."""
    return _current


def start(hub=None) -> Watcher | None:
    """Start watching (unless ARVEX_GLITCHES=0). Never raises: a watcher that can't start logs one line."""
    global _current
    if not enabled():
        log.info("The glitch watcher is off (ARVEX_GLITCHES=0)")
        return None
    try:
        _current = Watcher().start(hub)
    except Exception as exc:  # noqa: BLE001
        log.warning("Couldn't start the glitch watcher (%s)", type(exc).__name__)
        _current = None
    return _current


def stop() -> None:
    global _current
    if _current is not None:
        try:
            _current.stop()
        except Exception as exc:  # noqa: BLE001  shutdown carries on
            log.warning("The glitch watcher didn't stop cleanly (%s)", type(exc).__name__)
        _current = None
