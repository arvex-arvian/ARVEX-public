"""Where chat notes are kept: the ``summary`` table and the two switches in ``meta``.

Moved out of `summaries.py` (#1732); `arvex.summaries` imports every name here back, so old imports work.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Awaitable, Callable
from typing import TypeVar

from .store import Store
from .summaries_text import Summary, format_line

T = TypeVar("T")

MAX_STORED = 200
_LOAD_LIMIT = 50  # rows kept in RAM; the budget cuts this down further

_META_ENABLED = "summaries_enabled"
_META_NOTICE = "summaries_notice_given"


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


class SummaryStore:
    """The ``summary`` table plus the two switches in ``meta``. ``run`` is the memory store's worker."""

    def __init__(self, store: Store, run: Callable[[Callable[[], T]], Awaitable[T]]) -> None:
        self._store = store
        self._run = run
        self._cache: list[Summary] | None = None
        self._enabled: bool | None = None
        self._notice: bool | None = None

    def _meta(self, key: str) -> str | None:
        rows = self._store.execute("SELECT value FROM meta WHERE key = ?", (key,))
        return rows[0][0] if rows else None

    def _set_meta(self, key: str, value: str) -> None:
        self._store.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value))

    def _load(self) -> list[Summary]:  # worker thread only
        rows = self._store.execute(
            "SELECT text, created_at FROM summary ORDER BY id DESC LIMIT ?", (_LOAD_LIMIT,))
        self._cache = [Summary(r[0], r[1]) for r in rows]
        return self._cache

    def _add_now(self, text: str) -> None:  # worker thread only
        self._store.execute("INSERT INTO summary (text, created_at) VALUES (?, ?)", (text, _now()))
        self._store.execute(
            "DELETE FROM summary WHERE id NOT IN (SELECT id FROM summary ORDER BY id DESC LIMIT ?)",
            (MAX_STORED,))
        self._load()

    async def add(self, text: str) -> None:
        await self._run(lambda: self._add_now(text))

    async def add_first(self, text: str) -> None:
        """Set the notice flag and save the note in one worker call, so neither happens alone."""
        def work() -> None:
            self._set_meta(_META_NOTICE, "1")
            self._notice = True
            self._add_now(text)

        await self._run(work)

    async def newest(self, budget_chars: int) -> list[Summary]:
        """Newest first, whole notes only, as many as fit in ``budget_chars`` once formatted."""
        if budget_chars <= 0:
            return []
        cached = self._cache
        rows = cached if cached is not None else await self._run(self._load)
        chosen: list[Summary] = []
        used = 0
        for row in rows:
            used += len(format_line(row)) + 1
            if used > budget_chars:
                break
            chosen.append(row)
        return chosen

    async def delete_all(self) -> int:
        def work() -> int:
            count = int(self._store.execute("SELECT COUNT(*) FROM summary")[0][0])
            self._store.execute("DELETE FROM summary")
            self._cache = []
            return count

        return await self._run(work)

    async def enabled(self) -> bool:
        if self._enabled is None:
            self._enabled = await self._run(lambda: self._meta(_META_ENABLED) != "0")
        return self._enabled

    async def set_enabled(self, on: bool) -> None:
        await self._run(lambda: self._set_meta(_META_ENABLED, "1" if on else "0"))
        self._enabled = on

    async def notice_given(self) -> bool:
        if self._notice is None:
            self._notice = await self._run(lambda: self._meta(_META_NOTICE) == "1")
        return self._notice

    async def set_notice_given(self) -> None:
        await self._run(lambda: self._set_meta(_META_NOTICE, "1"))
        self._notice = True
