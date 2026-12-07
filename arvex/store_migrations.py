"""The schema steps of ARVEX's local database, in order (split from store.py, #1734).

Each feature adds its own tables by appending a function to ``MIGRATIONS``; never edit or reorder an
existing entry, because files in the wild already ran it. `arvex.store` re-exports every name here.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable

Migration = Callable[[sqlite3.Connection], None]


def _migration_1(conn: sqlite3.Connection) -> None:
    # Minimal base: a small key/value table. Features add their own tables as new migrations.
    conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")


def _migration_2(conn: sqlite3.Connection) -> None:
    # Long-term memory (#94): short facts the owner asked ARVEX to keep. An older build refuses
    # this schema (StoreVersionError), so rolling back needs a copy of the file from before.
    conn.execute(
        "CREATE TABLE memory (id INTEGER PRIMARY KEY, text TEXT NOT NULL UNIQUE COLLATE NOCASE, "
        "source TEXT NOT NULL, created_at TEXT NOT NULL, last_used_at TEXT NOT NULL)"
    )


def _migration_3(conn: sqlite3.Connection) -> None:
    # Password vault (#368): names, bound app or site and last use only. Never a value or user name;
    # those live in Windows Credential Manager.
    conn.execute(
        "CREATE TABLE vault (name TEXT PRIMARY KEY, kind TEXT NOT NULL, target TEXT NOT NULL, last_used_at TEXT)"
    )


def _migration_4(conn: sqlite3.Connection) -> None:
    # Short notes of past chats (#96). Same rollback note as migration 2.
    conn.execute("CREATE TABLE summary (id INTEGER PRIMARY KEY, text TEXT NOT NULL, created_at TEXT NOT NULL)")


def _migration_5(conn: sqlite3.Connection) -> None:
    # Named lists (shopping, to-do) and their items. ``key`` is the normalised name.
    conn.execute(
        "CREATE TABLE lists (id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, name TEXT NOT NULL, "
        "used_at REAL NOT NULL)"
    )
    conn.execute(
        "CREATE TABLE list_items (id INTEGER PRIMARY KEY, list_id INTEGER NOT NULL REFERENCES lists(id), "
        "text TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0, added_at REAL NOT NULL)"
    )
    conn.execute("CREATE INDEX list_items_by_list ON list_items (list_id)")


def _migration_6(conn: sqlite3.Connection) -> None:
    # Reminders (#90). ``due_at`` is local wall-clock 'YYYY-MM-DDTHH:MM:SS' with no offset, so
    # "every Monday at 9" stays at 9 across a clock change and a string compare orders it.
    # Same rollback note as migration 2: an older build refuses this file, so keep a copy from before.
    conn.execute(
        "CREATE TABLE reminders (id INTEGER PRIMARY KEY, text TEXT NOT NULL, due_at TEXT NOT NULL, "
        "repeat TEXT NOT NULL CHECK (repeat IN ('none', 'daily', 'weekly', 'weekdays')), "
        "status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'done', 'cancelled')), "
        "created_at TEXT NOT NULL, last_fired_at TEXT)"
    )
    conn.execute("CREATE INDEX reminders_due ON reminders (status, due_at)")


def _migration_7(conn: sqlite3.Connection) -> None:
    # Saved meeting notes (#358): one row per Markdown file in data/meetings/. ``file`` is the bare file
    # name, never a path. ``start_at`` and ``end_at`` are local wall-clock 'YYYY-MM-DDTHH:MM:SS'.
    # ``summary_json`` is the summary only, never the transcript. Same rollback note as migration 2.
    conn.execute(
        "CREATE TABLE meetings (id INTEGER PRIMARY KEY, file TEXT NOT NULL UNIQUE, topic TEXT NOT NULL, "
        "slug TEXT NOT NULL, start_at TEXT NOT NULL, end_at TEXT NOT NULL, local_only INTEGER NOT NULL, "
        "action_items INTEGER NOT NULL, summary_json TEXT NOT NULL)"
    )
    conn.execute("CREATE INDEX meetings_by_start ON meetings (start_at)")


def _migration_8(conn: sqlite3.Connection) -> None:
    # Daily log (#1120): whole turns, only once the owner said yes. ``at`` is local wall-clock
    # 'YYYY-MM-DDTHH:MM:SS', ``day`` is 'YYYY-MM-DD', ``tools`` a JSON list of tool or skill names only.
    # Same rollback note as migration 2.
    conn.execute(
        "CREATE TABLE daylog (id INTEGER PRIMARY KEY, at TEXT NOT NULL, day TEXT NOT NULL, source TEXT NOT NULL, "
        "user_text TEXT NOT NULL, reply_text TEXT NOT NULL, tools TEXT NOT NULL)"
    )
    conn.execute("CREATE INDEX daylog_by_day ON daylog (day)")
    try:
        conn.execute(
            "CREATE VIRTUAL TABLE daylog_fts USING fts5(user_text, reply_text, content='daylog', "
            "content_rowid='id', tokenize='unicode61 remove_diacritics 2')"
        )
    except sqlite3.OperationalError:
        return  # an SQLite built without FTS5: the daily log searches with LIKE instead
    conn.execute(
        "CREATE TRIGGER daylog_ai AFTER INSERT ON daylog BEGIN "
        "INSERT INTO daylog_fts (rowid, user_text, reply_text) VALUES (new.id, new.user_text, new.reply_text); END"
    )
    conn.execute(
        "CREATE TRIGGER daylog_ad AFTER DELETE ON daylog BEGIN "
        "INSERT INTO daylog_fts (daylog_fts, rowid, user_text, reply_text) "
        "VALUES ('delete', old.id, old.user_text, old.reply_text); END"
    )


# Ordered. Version N means the first N entries have run.
MIGRATIONS: list[Migration] = [
    _migration_1, _migration_2, _migration_3, _migration_4, _migration_5, _migration_6, _migration_7,
    _migration_8]
