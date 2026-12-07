"""Local embeddings for memory recall (#34, was GitHub #174): find a fact by what it means, not only by shared words.

"What's my wife's name?" shares no word with "Priya is married to me", so the word match in `FactStorage.recall`
missed it. With `ARVEX_MEMORY_EMBED_MODEL` set (for example `nomic-embed-text`), each fact and the question are
turned into vectors by the embedding model of the local Ollama on this PC, and a fact close enough in meaning counts
as a match too. Nothing leaves the PC, and ARVEX never downloads the model: `ollama pull <model>` is Dilshan's step.

Off when the setting is empty (the default). The HTTP calls run on this module's own threads, never on the memory
database worker and never inside a voice turn's memory budget: facts are embedded in the background (at start and
when saved), and the question gets QUESTION_SECONDS; slower than that, and that turn uses the words alone. Any error
(Ollama not running, the model missing) turns it off for RETRY_SECONDS. Vectors are kept in RAM by the fact's text,
each fact embedded once per run, and dropped when the fact is forgotten.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
import time
import urllib.request
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor

from .memory_vectors import THIS_PC, Vector, cosine, is_this_pc  # noqa: F401 - THIS_PC re-exported

log = logging.getLogger(__name__)

DEFAULT_URL = "http://127.0.0.1:11434"
TIMEOUT_SECONDS = 2.0
QUESTION_SECONDS = 0.05  # inside the turn's 0.1 s memory budget (brain.core.MEMORY_TIMEOUT)
RETRY_SECONDS = 600.0
MIN_SIMILARITY = 0.55  # below this a fact isn't about the question
WEIGHT = 3.0  # a close meaning counts like three shared words


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: urllib.request.Request, fp: object, code: int, msg: str, headers: object,
                         newurl: str) -> None:
        return None  # a redirect is an error: the text never goes anywhere but the address checked above


def _direct_opener() -> urllib.request.OpenerDirector:
    """No proxy (not even HTTP_PROXY or the Windows proxy settings) and no redirects: straight to this PC."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


_OPENER = _direct_opener()


class OllamaEmbedder:
    """POST /api/embeddings on the local Ollama; 127.0.0.1 only."""

    def __init__(self, model: str, url: str = DEFAULT_URL, timeout: float = TIMEOUT_SECONDS) -> None:
        self.model, self.url, self.timeout = model, url.rstrip("/"), timeout

    def __call__(self, text: str) -> Vector:
        body = json.dumps({"model": self.model, "prompt": text}).encode("utf-8")
        request = urllib.request.Request(f"{self.url}/api/embeddings", data=body,
                                         headers={"Content-Type": "application/json"})
        with _OPENER.open(request, timeout=self.timeout) as answer:
            vector = json.loads(answer.read()).get("embedding")
        if not isinstance(vector, list) or not vector:
            raise ValueError("no embedding in the answer")
        return [float(x) for x in vector]


class MeaningScorer:
    """How close each fact is to a question in meaning, or nothing while the embedder is failing or slow.

    Two threads of its own: one for the question (at most one in flight), one for the background job that embeds
    facts. `scores` itself makes no HTTP call, so the memory database worker never waits on Ollama.
    """

    def __init__(self, embed: Callable[[str], Vector], clock: Callable[[], float] = time.monotonic,
                 question_timeout: float = QUESTION_SECONDS) -> None:
        self._embed, self._clock = embed, clock
        self.question_timeout = question_timeout
        self._lock = threading.Lock()
        self._cache: dict[str, Vector] = {}
        self._waiting: list[str] = []  # facts the background job embeds next, oldest first
        self._asking: Future | None = None
        self._learning: Future | None = None
        self._off_until = 0.0
        self._closed = False
        self._told_slow = False  # one info line per run, then debug: the live check can tell slow from no match
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="arvex-embed")

    def _resting(self) -> bool:
        return self._clock() < self._off_until

    def _try_embed(self, text: str) -> Vector | None:
        """The vector, or None after turning meaning off for RETRY_SECONDS with one warning."""
        try:
            return self._embed(text)
        except Exception as exc:  # noqa: BLE001 - recall carries on with the words alone
            with self._lock:
                self._off_until = self._clock() + RETRY_SECONDS
            log.warning("Memory recall by meaning is off for %d minutes (%s); using shared words.",
                        RETRY_SECONDS // 60, type(exc).__name__)
            return None

    def _slow(self, why: str) -> None:
        if self._told_slow:
            log.debug("Memory recall by meaning skipped this turn: %s; using shared words.", why)
            return
        self._told_slow = True
        log.info("Memory recall by meaning skipped this turn: %s; using shared words (later ones log at debug).", why)

    async def embed_question(self, question: str) -> Vector | None:
        """The question's vector, or None (words alone this turn) when off, still busy or slower than the limit."""
        if self._closed or self._resting():
            return None
        if self._asking is not None and not self._asking.done():
            self._slow("the last question is still being embedded")
            return None
        self._asking = self._pool.submit(self._try_embed, question)
        try:
            return await asyncio.wait_for(asyncio.wrap_future(self._asking), self.question_timeout)
        except (TimeoutError, asyncio.TimeoutError):  # two classes on 3.10
            # the thread finishes on its own; the next question waits for it, the turn doesn't
            self._slow(f"the question took over {self.question_timeout * 1000:.0f} ms")
            return None

    def learn(self, facts: list[str]) -> None:
        """Embed these facts in the background (one job at a time), for the questions after this one."""
        with self._lock:
            self._waiting += [f for f in dict.fromkeys(facts) if f not in self._cache and f not in self._waiting]
            if self._closed or not self._waiting or self._clock() < self._off_until:
                return
            if self._learning is not None and not self._learning.done():
                return
            self._learning = self._pool.submit(self._learn_waiting)

    def _learn_waiting(self) -> None:
        while True:
            with self._lock:
                if self._closed or not self._waiting or self._clock() < self._off_until:
                    return
                fact = self._waiting[0]
            vector = self._try_embed(fact)
            with self._lock:
                if vector is None:
                    return  # off for a while; the facts still waiting are tried after that
                if self._waiting and self._waiting[0] == fact:
                    self._waiting.pop(0)
                    self._cache[fact] = vector

    def scores(self, asked: Vector | None, facts: list[str]) -> dict[str, float]:
        """fact -> extra score (WEIGHT x similarity) for the embedded facts close enough to `asked`; {} when it
        can't tell. Forgets vectors of facts no longer saved and queues the ones not embedded yet. No HTTP here."""
        current = set(facts)
        with self._lock:
            self._cache = {f: v for f, v in self._cache.items() if f in current}
            self._waiting = [f for f in self._waiting if f in current]
            known = dict(self._cache)
        self.learn(facts)
        if asked is None:
            return {}
        out = {}
        for fact, vector in known.items():
            similarity = cosine(asked, vector)
            if similarity >= MIN_SIMILARITY:
                out[fact] = WEIGHT * similarity
        return out

    def close(self) -> None:
        with self._lock:
            self._closed = True  # a running background job stops after its current fact, so quitting doesn't wait
        self._pool.shutdown(wait=False, cancel_futures=True)


def scorer_from_env() -> MeaningScorer | None:
    """The scorer `ARVEX_MEMORY_EMBED_MODEL` asks for, or None when it is empty (the default)."""
    model = os.environ.get("ARVEX_MEMORY_EMBED_MODEL", "").strip()
    if not model:
        return None
    url = os.environ.get("ARVEX_MEMORY_EMBED_URL", "").strip() or DEFAULT_URL
    if not is_this_pc(url):
        log.warning("ARVEX_MEMORY_EMBED_URL must be this PC (http://127.0.0.1); recall by meaning is off.")
        return None
    log.info("Memory recall by meaning: on (%s on this PC)", model)
    return MeaningScorer(OllamaEmbedder(model, url))
