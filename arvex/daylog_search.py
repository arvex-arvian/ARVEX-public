# Daily log reading and deleting: the search (FTS5, or LIKE without it), deleting a day or all, expiry.
# Part of arvex/daylog.py (#1728). `DayLog` inherits these; they use its store, worker, clock and helpers
# (`_has_fts`, `_entry`, `_optimize`).

from __future__ import annotations

import datetime as dt

from .daylog_base import FALLBACK_DAYS, SEARCH_LIMIT, LogEntry
from .memory import _words
from .training_files import forget as forget_training


class _DayLogSearch:
    """The reading and deleting half of `DayLog`; only used as its base class."""

    # --- reading ---

    async def search(self, topic: str, day: dt.date | None, limit: int = SEARCH_LIMIT) -> tuple[list[LogEntry], int]:
        """Matches for the topic words (best first) and/or the day (newest first), and how many there are."""
        words = sorted(_words(topic))
        since = (self._clock().date() - dt.timedelta(days=FALLBACK_DAYS)).isoformat()

        def work() -> tuple[list[LogEntry], int]:
            columns = "d.id, d.at, d.user_text, d.reply_text, d.tools"
            day_sql, day_args = (" AND d.day = ?", [day.isoformat()]) if day is not None else ("", [])
            if not words:
                if day is None:
                    return [], 0
                rows = self._store.execute(
                    "SELECT d.id, d.at, d.user_text, d.reply_text, d.tools FROM daylog d"
                    " WHERE d.day = ? ORDER BY d.at DESC, d.id DESC LIMIT ?",
                    (day.isoformat(), limit))
                total = self._store.execute("SELECT COUNT(*) FROM daylog WHERE day = ?", (day.isoformat(),))
            elif self._has_fts():
                # Each word quoted, so nothing said can become FTS syntax; a prefix, so "chat" finds "chats".
                query = " OR ".join(f'"{w}"*' for w in words)
                source = "FROM daylog_fts f JOIN daylog d ON d.id = f.rowid WHERE daylog_fts MATCH ?"
                rows = self._store.execute(
                    f"SELECT {columns} {source}{day_sql} ORDER BY bm25(daylog_fts), d.at DESC LIMIT ?",
                    (query, *day_args, limit))
                total = self._store.execute(f"SELECT COUNT(*) {source}{day_sql}", (query, *day_args))
            else:
                # Words are [a-z0-9] only (memory._words), so they hold no LIKE wildcards.
                match = " OR ".join("d.user_text LIKE ? OR d.reply_text LIKE ?" for _ in words)
                like = [p for w in words for p in (f"%{w}%", f"%{w}%")]
                source = f"FROM daylog d WHERE d.day >= ? AND ({match})"
                rows = self._store.execute(
                    f"SELECT {columns} {source}{day_sql} ORDER BY d.at DESC LIMIT ?",
                    (since, *like, *day_args, limit))
                total = self._store.execute(f"SELECT COUNT(*) {source}{day_sql}", (since, *like, *day_args))
            return [self._entry(r) for r in rows], int(total[0][0])

        return await self._run(work)

    # --- deleting ---

    # Each delete first removes the persona training files (#37) if they hold what is being forgotten. That runs
    # even when no row matches, and an error stops the delete, so asking again retries it.

    async def delete_day(self, day: dt.date) -> int:
        def work() -> int:
            forget_training(self._store.path, day=day.isoformat())
            n = int(self._store.execute("SELECT COUNT(*) FROM daylog WHERE day = ?", (day.isoformat(),))[0][0])
            if n:
                self._store.execute("DELETE FROM daylog WHERE day = ?", (day.isoformat(),))
                self._optimize()
            return n

        return await self._run(work)

    async def delete_all(self) -> int:
        def work() -> int:
            forget_training(self._store.path)
            n = int(self._store.execute("SELECT COUNT(*) FROM daylog")[0][0])
            self._store.execute("DELETE FROM daylog")
            self._optimize()
            self._store.execute("VACUUM")  # so the forgotten text is gone from the file, not just unlinked
            return n

        return await self._run(work)

    async def expire(self, today: dt.date) -> int:
        """Delete days older than ``keep_days``; returns how many rows went."""
        cutoff = (today - dt.timedelta(days=self.keep_days)).isoformat()

        def work() -> int:
            forget_training(self._store.path, before=cutoff)
            n = int(self._store.execute("SELECT COUNT(*) FROM daylog WHERE day < ?", (cutoff,))[0][0])
            if n:
                self._store.execute("DELETE FROM daylog WHERE day < ?", (cutoff,))
                self._optimize()
            return n

        return await self._run(work)
