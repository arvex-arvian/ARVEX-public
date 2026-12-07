"""The office reads from files on this PC and from Gitea's database, opened read only (#1634)."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any

from .local_checks import SETTINGS_KEYS, LocalSnapshot, SettingsFacts
from .office_checks import RunnerLabels
from .office_read_base import GITEA_DB_TIMEOUT, _labels_of, _seen, _time, file_mtime
from .self_checks import BACKUP_DAY, RUNNER_NAME, BackupNight, RunnerSeen

GITEA_DB = Path(r"C:\gitea\data\gitea.db")  # where it lives on DILSHAN, or ARVEX_GITEA_DB; elsewhere it isn't there
WINDOW_MAX_BYTES = 4096  # last-window.json is a few hundred bytes
LOCK_MAX_BYTES = 4096  # backup.lock is under a hundred
JOB_FAILED, JOB_CANCELLED = 2, 3  # Gitea's action_run_job.status
FAILED_ROWS = 1000  # a night's failed jobs are a few dozen at worst
SETTINGS_MAX_BYTES = 2**20  # a Claude settings file is a few kB


def read_runners(db_path: Path | None) -> tuple[RunnerSeen, ...] | None:
    """Each live runner's last check-in, from Gitea's own database, opened read only: its API lists runners to site
    admins alone, and the office token isn't one. None if no path is set, the file is missing or it can't be read.
    A name of an odd shape is shown by its row id, so that runner is still watched."""
    if db_path is None:
        return None
    try:
        with closing(sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True, timeout=GITEA_DB_TIMEOUT)) as db:
            rows = db.execute("SELECT id, name, last_online FROM action_runner "
                              "WHERE (deleted IS NULL OR deleted = 0) AND is_disabled = 0").fetchall()
    except (sqlite3.Error, ValueError):  # ValueError: a relative path has no URI
        return None
    return tuple(RunnerSeen(name if isinstance(name, str) and RUNNER_NAME.fullmatch(name) else f"runner-{row}",
                            _seen(seen)) for row, name, seen in rows)


def _agent_labels(raw: Any) -> frozenset[str]:
    """A runner row's labels (a JSON list in Gitea's database); an old runner keeps `name:docker://image` there."""
    try:
        found = json.loads(raw) if isinstance(raw, str) else None
    except (ValueError, RecursionError):
        return frozenset()
    if not isinstance(found, list):
        return frozenset()
    return _labels_of([v.split(":", 1)[0] if isinstance(v, str) else v for v in found])


def read_runner_labels(db_path: Path | None) -> tuple[RunnerLabels, ...] | None:
    """Each live runner's labels and last check-in (#1334), from Gitea's database opened read only: the office token
    can't list the runners. None if no path is set, the file can't be read or it has no runner: then no job can be
    judged unrunnable and the fast lane is UNKNOWN. Names are never read."""
    if db_path is None:
        return None
    try:
        with closing(sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True, timeout=GITEA_DB_TIMEOUT)) as db:
            rows = db.execute("SELECT agent_labels, last_online FROM action_runner "
                              "WHERE (deleted IS NULL OR deleted = 0) AND is_disabled = 0").fetchall()
    except (sqlite3.Error, ValueError):  # ValueError: a relative path has no URI
        return None
    return tuple(RunnerLabels(_agent_labels(labels), _seen(seen)) for labels, seen in rows) or None


def read_backup_night(window: Path | None, db_path: Path | None) -> BackupNight | None:
    """The last backup's window from the file backup.ps1 writes (#1455), and when each job that failed or was
    cancelled since Gitea stopped stopped, from Gitea's database opened read only. None if either can't be read."""
    if window is None or db_path is None:
        return None
    try:
        with window.open("rb") as file:
            raw = file.read(WINDOW_MAX_BYTES + 1)
        data = json.loads(raw.decode("utf-8-sig")) if len(raw) <= WINDOW_MAX_BYTES else None
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    day, end = data.get("day"), _time(data.get("end"))
    start = _time(data.get("gitea_stopped")) or _time(data.get("start"))
    if not isinstance(day, str) or not BACKUP_DAY.fullmatch(day) or start is None or end is None:
        return None
    try:
        with closing(sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True, timeout=GITEA_DB_TIMEOUT)) as db:
            rows = db.execute("SELECT stopped FROM action_run_job WHERE status IN (?, ?) AND stopped >= ? LIMIT ?",
                              (JOB_FAILED, JOB_CANCELLED, int(start.timestamp()), FAILED_ROWS)).fetchall()
    except (sqlite3.Error, ValueError):  # ValueError: a relative path has no URI
        return None
    return BackupNight(day, start, end, tuple(at for (stopped,) in rows if (at := _seen(stopped)) is not None))


def read_backup_lock(lock: Path | None) -> datetime | None:
    """When the running backup took Gitea (#1692): the `start` in the backup.lock that backup.ps1 writes before it
    stops Gitea and deletes once Gitea is back. None if no path is set, there is no lock, or it can't be read."""
    if lock is None:
        return None
    try:
        with lock.open("rb") as file:
            raw = file.read(LOCK_MAX_BYTES + 1)
        data = json.loads(raw.decode("utf-8-sig")) if len(raw) <= LOCK_MAX_BYTES else None
    except (OSError, ValueError, RecursionError):
        return None
    return _time(data.get("start")) if isinstance(data, dict) else None


def read_settings(path: Path | None) -> SettingsFacts | None:
    """Whether the office Claude settings file is valid JSON whose top level is an object, and which of SETTINGS_KEYS
    it lacks. Read only. None if no path is set, the file is missing, too big or can't be read: that is UNKNOWN, not
    "fine". The text and the parse error (which quotes the document) are never kept, logged or returned."""
    if path is None:
        return None
    try:
        with path.open("rb") as file:
            raw = file.read(SETTINGS_MAX_BYTES + 1)
    except OSError:
        return None
    if len(raw) > SETTINGS_MAX_BYTES:
        return None
    try:
        data = json.loads(raw.decode("utf-8-sig"))  # Notepad's byte order mark is allowed
    except (ValueError, RecursionError):  # UnicodeDecodeError and JSONDecodeError are ValueErrors; deep nesting
        return SettingsFacts(False)
    if not isinstance(data, dict):
        return SettingsFacts(False)
    return SettingsFacts(True, tuple(key for key in SETTINGS_KEYS if key not in data))


async def read_local(settings: Path | None, feed: Path | None, runner_db: Path | None,
                     gitea_up: bool, hq: Path | None = None) -> LocalSnapshot:
    """What the local check needs, all from files on this PC, off the event loop. `hq` None: HQ's data isn't watched."""
    facts, feed_at, runners, hq_at = await asyncio.gather(asyncio.to_thread(read_settings, settings),
                                                          asyncio.to_thread(file_mtime, feed),
                                                          asyncio.to_thread(read_runners, runner_db),
                                                          asyncio.to_thread(file_mtime, hq))
    return LocalSnapshot(facts, feed_at, runners, gitea_up, hq_at, hq_missing=hq is not None and hq_at is None)
