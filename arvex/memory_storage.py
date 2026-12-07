"""Saving, finding and deleting remembered facts in the local database. Split out of `arvex/memory.py` (#1731).

`MemoryStore` gets these methods from `FactStorage`. Every query runs on its one database worker thread
(`_run`), so the asyncio loop and the face never wait on the disk.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from .memory_facts import (
    _FACT_OVERHEAD,
    MAX_FACT_CHARS,
    MAX_FACTS,
    SAID_FULL,
    SAID_KNOWN,
    SAID_NO_FACT,
    SAID_SECRET,
    SAID_TOO_LONG,
    Fact,
    MemoryRefused,
    _now,
    clean_fact,
    fact_key,
)
from .memory_words import _GENERIC_RECALL, _words, looks_secret
from .store import Store


class Meaning(Protocol):
    """What recall needs from `memory_embed.MeaningScorer` (#34), without importing it."""

    async def embed_question(self, question: str) -> list[float] | None: ...

    def scores(self, asked: list[float] | None, facts: list[str]) -> dict[str, float]: ...

    def learn(self, facts: list[str]) -> None: ...

    def close(self) -> None: ...


class FactStorage:
    """The facts table, for `MemoryStore` (which sets `_store` and `last_saved_id` and has `_run` and `reset`)."""

    _store: Store
    last_saved_id: int | None
    _run: Callable[[Callable[[], Any]], Awaitable[Any]]
    reset: Callable[[], None]
    meaning: Meaning | None = None  # set when recall by meaning is on (#34), else words only

    async def add(self, fact: str, source: str = "asked") -> int:
        fact = clean_fact(fact)
        if not fact:
            raise MemoryRefused(SAID_NO_FACT)
        if len(fact) > MAX_FACT_CHARS:
            raise MemoryRefused(SAID_TOO_LONG)
        if looks_secret(fact):
            raise MemoryRefused(SAID_SECRET)

        key = fact_key(fact)

        def work() -> int:
            if any(fact_key(row["text"]) == key for row in self._store.execute("SELECT text FROM memory")):
                raise MemoryRefused(SAID_KNOWN)
            if self._store.execute("SELECT COUNT(*) FROM memory")[0][0] >= MAX_FACTS:
                raise MemoryRefused(SAID_FULL)
            now = _now()
            self._store.execute(
                "INSERT INTO memory (text, source, created_at, last_used_at) VALUES (?, ?, ?, ?)",
                (fact, source, now, now),
            )
            return int(self._store.execute("SELECT last_insert_rowid()")[0][0])

        fact_id = await self._run(work)
        self.last_saved_id = fact_id
        if self.meaning is not None:
            self.meaning.learn([fact])  # embedded in the background, ready for a later question
        return fact_id

    async def delete(self, fact_id: int) -> bool:
        def work() -> bool:
            found = bool(self._store.execute("SELECT 1 FROM memory WHERE id = ?", (fact_id,)))
            self._store.execute("DELETE FROM memory WHERE id = ?", (fact_id,))
            return found

        deleted = await self._run(work)
        if deleted and self.last_saved_id == fact_id:
            self.last_saved_id = None
        return deleted

    async def all(self) -> list[Fact]:
        rows = await self._run(lambda: self._store.execute(
            "SELECT id, text, created_at, last_used_at FROM memory ORDER BY id"))
        return [Fact(*tuple(r)) for r in rows]

    async def count(self) -> int:
        rows = await self._run(lambda: self._store.execute("SELECT COUNT(*) FROM memory"))
        return int(rows[0][0])

    async def recent(self, n: int) -> list[Fact]:
        """The `n` newest facts, newest first."""
        rows = await self._run(lambda: self._store.execute(
            "SELECT id, text, created_at, last_used_at FROM memory ORDER BY id DESC LIMIT ?", (n,)))
        return [Fact(*tuple(r)) for r in rows]

    async def delete_all(self) -> int:
        """Delete every fact and any waiting consent; returns how many facts there were."""
        def work() -> int:
            n = int(self._store.execute("SELECT COUNT(*) FROM memory")[0][0])
            self._store.execute("DELETE FROM memory")
            return n

        deleted = await self._run(work)
        self.reset()
        return deleted

    async def forget_matching(self, text: str) -> list[str]:
        """Delete the one fact that best matches `text`; empty or "that" means the last one saved."""
        wanted = _words(text)
        last_id = self.last_saved_id  # read and cleared here on the loop, never on the worker thread

        def work() -> tuple[int, str] | None:
            rows = self._store.execute("SELECT id, text FROM memory ORDER BY id DESC")
            target = None
            if not wanted:
                target = next((r for r in rows if r["id"] == last_id), None)
            else:
                best = 0
                for row in rows:  # newest first, so ties go to the newest
                    score = len(wanted & _words(row["text"]))
                    if score > best:
                        best, target = score, row
            if target is None:
                return None
            self._store.execute("DELETE FROM memory WHERE id = ?", (target["id"],))
            return target["id"], target["text"]

        gone = await self._run(work)
        if gone is None:
            return []
        if self.last_saved_id == gone[0]:
            self.last_saved_id = None
        return [gone[1]]

    async def recall(self, query: str, budget_chars: int = 600, limit: int = 8) -> list[Fact]:
        """Facts that share words with `query` (or, with `meaning`, are close to it in meaning, #34), best first,
        whole facts within `budget_chars`."""
        wanted = _words(query)
        generic = bool(_GENERIC_RECALL.search(query))
        meaning = self.meaning
        # Off the database worker and under its own short limit; None means words alone this turn.
        asked = await meaning.embed_question(query) if meaning is not None else None

        def work() -> list[Fact]:
            rows = self._store.execute(
                "SELECT id, text, created_at, last_used_at FROM memory ORDER BY last_used_at DESC, id DESC")
            rows = list(rows)
            close = meaning.scores(asked, [row["text"] for row in rows]) if meaning is not None else {}
            scored = []
            for row in rows:  # already most recently used first; the sort below is stable
                score = len(wanted & _words(row["text"])) + close.get(row["text"], 0.0)
                if score or generic:
                    scored.append((score, Fact(*tuple(row))))
            scored.sort(key=lambda pair: -pair[0])
            chosen: list[Fact] = []
            used = 0
            for _, fact in scored[:limit]:
                if used + len(fact.text) + _FACT_OVERHEAD > budget_chars:
                    continue
                chosen.append(fact)
                used += len(fact.text) + _FACT_OVERHEAD
            if chosen:
                now = _now()
                for fact in chosen:
                    self._store.execute("UPDATE memory SET last_used_at = ? WHERE id = ?", (now, fact.id))
            return chosen

        return await self._run(work)
