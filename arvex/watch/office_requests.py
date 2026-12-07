"""Dilshan's own requests to the office (#1060): the tickets he steered, queued or started by voice.

`office_control` remembers each ticket number with the time he asked, and the office alerts tell him once a PR
that names one of them has merged ("Your request is ready: ticket 1022 is merged."). Kept in
`data/office_requests.json` next to the database: ticket numbers and times only, at most MAX_TICKETS, each for
KEEP_FOR. A told ticket leaves the file before the line is said, so it is told once, also across a restart.
Nothing is written to Gitea.

The functions here do file I/O: callers run them in a thread. One lock serialises them, so a voice command and
a poll never write the file at the same time.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Final

from .github import count_word
from .office_checks import MergedFacts

log = logging.getLogger(__name__)

SAVED_FILE: Final = "office_requests.json"
MAX_TICKETS: Final = 50
KEEP_FOR: Final = timedelta(days=14)
SAY_NUMBERS_UP_TO: Final = 3  # four or more ready at once: the count only, so the line stays short

_lock = threading.Lock()


def _iso(when: datetime) -> str:
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _time(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo is not None else None


def _read(path: Path) -> dict[int, datetime]:
    """The saved requests. A missing file is none; a broken one is logged and starts afresh. Raises OSError."""
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        data = None
    tickets = data.get("tickets") if isinstance(data, dict) and data.get("v") == 1 else None
    if not isinstance(tickets, dict):
        log.warning("The saved office requests in %s can't be read; starting afresh.", path.name)
        return {}
    out: dict[int, datetime] = {}
    for key, value in tickets.items():
        when = _time(value)
        if isinstance(key, str) and key.isdigit() and int(key) > 0 and when is not None:
            out[int(key)] = when
    return out


def _write(path: Path, asked: dict[int, datetime]) -> None:
    """Through a temp file, so a crash never leaves half a file. Raises OSError."""
    text = json.dumps({"v": 1, "tickets": {str(n): _iso(when) for n, when in sorted(asked.items())}})
    tmp = path.with_name(path.name + ".tmp")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _live(asked: dict[int, datetime], now: datetime) -> dict[int, datetime]:
    """Only requests from the last KEEP_FOR, the newest MAX_TICKETS of them."""
    fresh = {n: when for n, when in asked.items() if now - when < KEEP_FOR}
    newest = sorted(fresh.items(), key=lambda item: item[1], reverse=True)[:MAX_TICKETS]
    return dict(newest)


def remember(path: Path, numbers: Iterable[int], now: datetime) -> None:
    """Note that Dilshan asked for these tickets now. Raises OSError."""
    with _lock:
        asked = _read(path)
        asked.update({n: now for n in numbers})
        _write(path, _live(asked, now))


def ready_tickets(asked: dict[int, datetime], merged: Iterable[MergedFacts]) -> list[int]:
    """The requested tickets that a PR merged after the request names, lowest number first. Pure."""
    return sorted(n for n, when in asked.items() if any(n in m.tickets and m.merged_at >= when for m in merged))


def take_ready(path: Path, merged: tuple[MergedFacts, ...], now: datetime) -> dict[int, datetime]:
    """The requested tickets now merged, lowest number first, each with the time it was asked. They leave the file
    before this returns, so each is told once. Raises OSError, and then nothing was taken."""
    with _lock:
        stored = _read(path)
        asked = _live(stored, now)
        ready = {n: asked.pop(n) for n in ready_tickets(asked, merged)}
        if asked != stored:
            _write(path, asked)
        return ready


def give_back(path: Path, taken: dict[int, datetime], now: datetime) -> None:
    """Put taken tickets back with the times they were asked, when their line couldn't be told: a ready event
    happens only once, so it is told on the next poll instead. A ticket asked again meanwhile keeps the newer time.
    Raises OSError."""
    with _lock:
        asked = _read(path)
        for n, when in taken.items():
            asked.setdefault(n, when)
        _write(path, _live(asked, now))


def ready_line(numbers: list[int]) -> str:
    """The pushed and spoken line (conversation-designer, #1060): fixed words and ticket numbers, never a title."""
    n = len(numbers)
    if n == 1:
        return f"Your request is ready: ticket {numbers[0]} is merged."
    many = count_word(n)
    many = many[:1].upper() + many[1:]
    if n > SAY_NUMBERS_UP_TO:
        return f"{many} of your requests are ready."
    listed = ", ".join(str(t) for t in numbers[:-1]) + f" and {numbers[-1]}"
    return f"{many} of your requests are ready: tickets {listed} are merged."
