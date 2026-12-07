"""Long-term memory: short facts the owner asked ARVEX to keep, stored in the local database.

Every database call runs on one worker thread (see ``store.py``), so the asyncio loop and the
face never wait on the disk. Nothing here touches the network. Recalled facts are added to
the prompt, so they do reach Claude; they are never saved without the owner's say-so, which
the tools in ``tools/memory.py`` check against the owner's own words.

The fact and what ARVEX says live in `memory_facts.py`, reading the owner's words in `memory_words.py` and the
database queries in `memory_storage.py` (#1731); every public name is imported back here.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import TypeVar

from .memory_facts import (  # noqa: F401
    _FACT_OVERHEAD,
    MAX_FACT_CHARS,
    MAX_FACTS,
    READ_IN_FULL,
    READ_LATEST,
    SAID_ACCEPTED,
    SAID_DB_FAILED,
    SAID_DECLINED,
    SAID_FORGOT,
    SAID_FULL,
    SAID_KNOWN,
    SAID_MEMORY_OFF,
    SAID_NO_FACT,
    SAID_NOTHING_ON_FILE,
    SAID_NOTHING_PENDING,
    SAID_NOTHING_TO_FORGET,
    SAID_PAGE_CLOSED,
    SAID_PAGE_OPEN,
    SAID_SAVED,
    SAID_SECRET,
    SAID_TOO_LONG,
    SAID_WIPE_CANCELLED,
    SAID_WIPED,
    Fact,
    MemoryRefused,
    _now,
    _sentence,
    clean_fact,
    fact_key,
    spoken_list,
)
from .memory_storage import FactStorage
from .memory_words import (  # noqa: F401
    _CANCEL,
    _DO_IT,
    _FORGET,
    _GENERIC_RECALL,
    _LEAD,
    _NO,
    _REMEMBER,
    _SECRET,
    _STOP_WORDS,
    _WIPE_CONFIRM,
    _WORD,
    _YES,
    _plain,
    _words,
    is_confirm_no,
    is_confirm_yes,
    is_forget_request,
    is_no,
    is_remember_request,
    is_wipe_confirm,
    is_yes,
    looks_secret,
)
from .store import Store

T = TypeVar("T")

WIPE_ARMED_SECONDS = 60.0  # a forget-all question lapses after this long, even if nobody answers


class MemoryStore(FactStorage):
    def __init__(self, store: Store) -> None:
        self._store = store
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="arvex-memory")
        self._turn = 0
        self._pending: tuple[str, int] | None = None  # (fact, turn it was suggested on)
        self.last_saved_id: int | None = None
        self._wipe_armed_at: float | None = None  # RAM only, so a restart disarms it

    @property
    def store(self) -> Store:
        return self._store

    async def _run(self, fn: Callable[[], T]) -> T:
        return await asyncio.get_running_loop().run_in_executor(self._executor, fn)

    async def run(self, fn: Callable[[], T]) -> T:
        """Run ``fn`` on the database worker thread (other features share it; there is one connection)."""
        return await self._run(fn)

    def warm_meaning(self) -> None:
        """Start embedding every saved fact in the background, so recall by meaning works from the first turn (#34)."""
        meaning = self.meaning
        if meaning is not None:
            self._executor.submit(lambda: meaning.learn([row["text"] for row in self._store.execute(
                "SELECT text FROM memory")]))

    def close(self) -> None:
        if self.meaning is not None:
            self.meaning.close()
        self._executor.shutdown(wait=True)
        self._store.close()

    # --- consent state (kept in RAM only) ---

    def begin_turn(self, user_text: str) -> None:
        """Call once per user utterance. A suggestion lives for exactly one following turn."""
        self._turn += 1
        if self._pending is not None and (is_no(user_text) or self._pending[1] < self._turn - 1):
            self._pending = None

    def suggest(self, fact: str) -> None:
        self._pending = (fact, self._turn)

    def pending_for_answer(self) -> str | None:
        """The fact suggested on the previous turn, if the user's answer can still accept it."""
        if self._pending is not None and self._pending[1] == self._turn - 1:
            return self._pending[0]
        return None

    def clear_pending(self) -> None:
        self._pending = None

    def reset(self) -> None:
        self._pending = None
        self.last_saved_id = None
        self._wipe_armed_at = None

    def arm_forget_all(self) -> None:
        """ARVEX asked "wipe everything?"; only the very next utterance can confirm it."""
        self._wipe_armed_at = time.monotonic()

    def take_forget_all(self) -> bool:
        """True if a forget-all question is waiting for this utterance. Either way it is disarmed."""
        armed_at, self._wipe_armed_at = self._wipe_armed_at, None
        return armed_at is not None and time.monotonic() - armed_at <= WIPE_ARMED_SECONDS
