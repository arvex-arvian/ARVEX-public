"""The one local SQLite database ARVEX keeps on this PC (``data/arvex.db``).

Reminders, to-dos, memory and the action log share this file. Nothing here touches the
network. Each feature adds its own tables by appending a function to ``MIGRATIONS`` in
``store_migrations.py``; never edit or reorder an existing entry, because files in the wild already ran it.

How to use it:
- A ``Store`` holds one connection and is for one thread at a time (no locking inside). It may be built
  on one thread and then used from a worker thread.
- From the asyncio loop, do not call it directly: run each call on one worker thread,
  e.g. ``await loop.run_in_executor(store_executor, store.execute, sql, params)`` with a
  one-worker executor, so the loop and the face never wait on the disk.
- Call ``close()`` when done (or use ``with Store(path) as store``).

The schema version lives in ``PRAGMA user_version``. A file from a newer ARVEX raises
``StoreVersionError`` and is never modified.
"""

from __future__ import annotations

import contextlib
import os
import sqlite3
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from .store_migrations import (  # noqa: F401
    MIGRATIONS,
    Migration,
    _migration_1,
    _migration_2,
    _migration_3,
    _migration_4,
    _migration_5,
    _migration_6,
    _migration_7,
    _migration_8,
)


class StoreError(Exception):
    """The database could not be opened or upgraded."""


class StoreVersionError(StoreError):
    """The file was written by a newer ARVEX than this code."""


class Store:
    def __init__(
        self,
        path: Path | str,
        migrations: list[Migration] | None = None,
        timeout: float = 5.0,
    ) -> None:
        self.path = Path(path)
        self._migrations = MIGRATIONS if migrations is None else migrations
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            # Create it ourselves, user-only where the OS honours it (Windows mostly
            # ignores the mode), before SQLite opens it. An empty file is a valid database.
            with contextlib.suppress(OSError):
                os.close(os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        # isolation_level=None: transactions are explicit, so DDL can roll back.
        # check_same_thread=False: the Store may be built on one thread and used on a worker;
        # callers keep to one thread at a time (see the module docstring).
        try:
            self._conn = sqlite3.connect(
                self.path, timeout=timeout, isolation_level=None, check_same_thread=False
            )
        except sqlite3.Error as exc:
            raise StoreError(f"Cannot open database {self.path}: {exc}") from exc
        try:
            self._conn.row_factory = sqlite3.Row
            self._migrate()
        except BaseException:
            self._conn.close()
            raise

    @property
    def version(self) -> int:
        return int(self._conn.execute("PRAGMA user_version").fetchone()[0])

    def _migrate(self) -> None:
        current = self.version
        target = len(self._migrations)
        if current > target:
            raise StoreVersionError(
                f"{self.path} is schema version {current}, but this ARVEX only knows up to {target}. "
                "It was made by a newer ARVEX; update ARVEX instead of opening it."
            )
        for number in range(current + 1, target + 1):
            try:
                self._conn.execute("BEGIN IMMEDIATE")
            except sqlite3.Error as exc:
                raise StoreError(f"Database migration {number} could not start: {exc}") from exc
            try:
                self._migrations[number - 1](self._conn)
                # user_version can't be a bound parameter; number is our own int.
                self._conn.execute(f"PRAGMA user_version = {number}")
                self._conn.execute("COMMIT")
            except BaseException as exc:
                with contextlib.suppress(sqlite3.Error):
                    self._conn.execute("ROLLBACK")
                if isinstance(exc, Exception):
                    raise StoreError(f"Database migration {number} failed: {exc}") from exc
                raise

    def execute(self, sql: str, params: Iterable[Any] = ()) -> list[sqlite3.Row]:
        """Run one statement (it commits on its own) and return any rows."""
        return self._conn.execute(sql, tuple(params)).fetchall()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> Store:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
