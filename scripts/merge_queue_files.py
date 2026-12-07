"""The merge queue's lock and saved state on disk (moved out of scripts/merge_queue.py in #1773).

scripts/merge_queue.py re-exports the names here, so `from scripts.merge_queue import acquire` keeps working.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from arvex.watch.merge_queue import IDLE, QueueState, state_from_json
from arvex.watch.office_state import _iso, _time, save_atomic

LOCK_STALE = timedelta(minutes=30)


def acquire(path: Path, now: datetime) -> bool:
    """Take the lock: a file created only if it isn't there. One left by a run that died counts after 30 min."""
    path.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            if not _stale(path, now):
                return False
            try:
                path.unlink()
            except OSError:
                return False
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps({"pid": os.getpid(), "at": _iso(now)}))
        return True
    return False


def _stale(path: Path, now: datetime) -> bool:
    try:
        held = _time(json.loads(path.read_text(encoding="utf-8")).get("at"))
    except (OSError, ValueError, AttributeError):
        held = None
    if held is None:
        try:
            held = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
        except OSError:
            return False
    return now - held >= LOCK_STALE


def release(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass  # gone already; at worst the next run waits for it to go stale


def load_queue(path: Path) -> QueueState:
    try:
        return state_from_json(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return IDLE


def _write(path: Path, text: str) -> None:
    try:
        save_atomic(path, text)
    except OSError:
        print(f"Couldn't write {path.name}")
