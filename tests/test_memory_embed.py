"""Memory recall by meaning (#34): a fact close to the question in meaning is found even with no shared word; off by
default, and any trouble or slowness falls back to the word match. A fake embedder: no Ollama, no model, no network."""

import asyncio
import datetime as dt
import json
import logging
import threading
import urllib.request

import pytest

from arvex import memory_embed as me
from arvex.brain import Brain
from arvex.memory import MemoryStore
from arvex.store import Store

from .fakes import FakeClient

# A tiny "meaning" space: each fact or question becomes how much it is about family, food and work.
TOPICS = {"family": ("wife", "married", "priya", "husband", "mum"), "food": ("eat", "food", "allergic", "peanuts"),
          "work": ("job", "office", "boss", "work")}


def fake_embed(text: str) -> list[float]:
    words = text.lower().replace("?", " ").replace("'", " ").split()
    return [float(sum(w in topic for w in words)) + 0.01 for topic in TOPICS.values()]


@pytest.fixture
def memory(tmp_path):
    store = MemoryStore(Store(tmp_path / "arvex.db"))
    yield store
    store.close()


def scorer(embed=fake_embed, **kwargs) -> me.MeaningScorer:
    kwargs.setdefault("question_timeout", 5.0)  # CI runners are slow; the real limit is tested below
    return me.MeaningScorer(embed, **kwargs)


async def learned(memory):
    """Wait until the background job has embedded every saved fact."""
    memory.warm_meaning()
    await memory.run(lambda: None)  # the facts are read and queued
    job = memory.meaning._learning
    if job is not None:
        await asyncio.wrap_future(job)


async def test_a_fact_with_no_shared_word_is_found_by_meaning(memory):
    await memory.add("Priya is married to me")
    await memory.add("I am allergic to peanuts")
    assert await memory.recall("what is the name of my wife?") == []  # words alone: nothing shared
    memory.meaning = scorer()
    await learned(memory)
    found = await memory.recall("what is the name of my wife?")
    assert [f.text.rstrip(".") for f in found] == ["Priya is married to me"]


async def test_a_fact_saved_later_is_embedded_in_the_background(memory):
    memory.meaning = scorer()
    await memory.add("Priya is married to me")
    await asyncio.wrap_future(memory.meaning._learning)
    assert [f.text.rstrip(".") for f in await memory.recall("who is my wife")] == ["Priya is married to me"]


async def test_shared_words_still_count_and_rank_with_meaning(memory):
    await memory.add("My boss is called Sam")
    await memory.add("My wife Priya works at the office")
    memory.meaning = scorer()
    await learned(memory)
    found = [f.text for f in await memory.recall("who is my boss at work")]
    assert found[0].startswith("My boss is called Sam")


async def test_a_failing_embedder_falls_back_to_words_and_rests(memory, caplog):
    calls = []

    def broken(text):
        calls.append(text)
        raise ConnectionError("Ollama isn't running")

    now = [100.0]
    await memory.add("I like green tea")
    memory.meaning = scorer(broken, clock=lambda: now[0])
    with caplog.at_level(logging.WARNING):
        assert [f.text for f in await memory.recall("green tea please")]  # the words still find it
        assert [f.text for f in await memory.recall("green tea please")]
    assert len(calls) == 1  # off for RETRY_SECONDS after the first failure
    assert "recall by meaning is off" in caplog.text
    now[0] += me.RETRY_SECONDS
    await memory.recall("green tea please")
    assert len(calls) == 2


async def test_a_slow_embedder_never_costs_the_turn_its_memory(memory):
    """A cold model or a long first run: the turn still gets the word matches inside Brain's memory limit, and the
    next turn and a save don't queue behind the stuck call."""
    release = threading.Event()

    def slow(text):
        release.wait(10)
        return fake_embed(text)

    await memory.add("I like green tea")
    memory.meaning = scorer(slow, question_timeout=0.05)
    memory.warm_meaning()  # the background job is stuck too
    client = FakeClient([["Green tea, sir."], ["Noted."]])
    brain = Brain(client, model="claude-opus-5-5", memory=memory, memory_timeout=2.0)
    try:
        now = dt.datetime(2026, 11, 29, 9, 30)
        assert "".join([p async for p in brain.reply("Which tea do I like?", now=now)]) == "Green tea, sir."
        assert "I like green tea" in client.requests[0]["messages"][-1]["content"]
        assert "".join([p async for p in brain.reply("And which tea again?", now=now)]) == "Noted."
        assert "I like green tea" in client.requests[1]["messages"][-1]["content"]  # this turn's message
        await asyncio.wait_for(memory.add("I take no sugar"), 2.0)
    finally:
        release.set()


async def test_a_slow_question_is_logged_once_then_at_debug(caplog):
    """Waits for the embed thread to start instead of racing a 10 ms timeout: on a busy runner a job that hasn't
    started yet is cancelled at the timeout, and the next question would then not find one still running."""
    started, release = threading.Event(), threading.Event()

    def slow(text):
        started.set()
        release.wait(10)
        return fake_embed(text)

    meaning = scorer(slow)
    try:
        with caplog.at_level(logging.DEBUG, logger=me.__name__):
            first = asyncio.create_task(meaning.embed_question("who is my wife"))
            assert await asyncio.to_thread(started.wait, 5)  # on the embed thread now
            assert await meaning.embed_question("who is my wife") is None  # the last one is still running
            release.set()
            assert await first == fake_embed("who is my wife")
            release.clear()
            meaning.question_timeout = 0.01
            assert await meaning.embed_question("who is my wife") is None  # too slow
        records = [r for r in caplog.records if r.name == me.__name__]  # not other tests' or asyncio's lines
        assert [r.levelno for r in records] == [logging.INFO, logging.DEBUG]
        assert "still being embedded" in records[0].getMessage()
        assert "took over 10 ms" in records[1].getMessage()
    finally:
        release.set()
        meaning.close()


async def test_the_python_3_10_timeout_class_also_falls_back(monkeypatch):
    """On 3.10 `asyncio.wait_for` raises `asyncio.TimeoutError`, which isn't the builtin `TimeoutError` there."""

    class OldTimeout(Exception):
        pass

    async def times_out(awaitable, timeout):
        awaitable.cancel()
        raise OldTimeout

    monkeypatch.setattr(me.asyncio, "TimeoutError", OldTimeout)
    monkeypatch.setattr(me.asyncio, "wait_for", times_out)
    meaning = scorer()
    try:
        assert await meaning.embed_question("who is my wife") is None
    finally:
        meaning.close()


def test_close_stops_the_background_job_after_the_current_fact():
    started, release, seen = threading.Event(), threading.Event(), []

    def slow(text):
        seen.append(text)
        started.set()
        release.wait(10)
        return fake_embed(text)

    meaning = scorer(slow)
    meaning.learn(["one fact", "two facts", "three facts"])
    assert started.wait(5)
    job = meaning._learning
    meaning.close()
    release.set()
    job.result(5)
    assert seen == ["one fact"]  # quitting doesn't wait for every waiting fact
    meaning.learn(["four facts"])  # and nothing new starts after close
    assert meaning._learning is job


def test_each_fact_is_embedded_once_and_forgotten_facts_are_dropped():
    seen = []

    def counting(text):
        seen.append(text)
        return fake_embed(text)

    meaning = scorer(counting)
    facts = ["Priya is married to me", "I eat peanuts"]
    for _ in range(2):
        meaning.learn(facts)
        meaning._learning.result(5)
    assert seen.count("Priya is married to me") == 1 and seen.count("I eat peanuts") == 1
    assert set(meaning.scores(fake_embed("my wife"), ["I eat peanuts"])) <= {"I eat peanuts"}
    assert set(meaning._cache) == {"I eat peanuts"}  # the forgotten fact's vector is gone
    meaning.close()


def test_scores_never_calls_the_embedder():
    def no_http(text):
        raise AssertionError("scores must not embed")

    meaning = scorer(no_http, clock=lambda: 0.0)
    meaning._off_until = 1.0  # resting, so learn() starts no job either
    meaning._cache["Priya is married to me"] = [1.0, 0.0, 0.0]
    assert meaning.scores([1.0, 0.0, 0.0], ["Priya is married to me", "Not embedded yet"]) == {
        "Priya is married to me": pytest.approx(me.WEIGHT)}
    assert meaning._waiting == ["Not embedded yet"]  # queued for the background job, not embedded here
    meaning.close()


def test_cosine():
    assert me.cosine([1, 0], [1, 0]) == pytest.approx(1.0)
    assert me.cosine([1, 0], [0, 1]) == 0.0
    assert me.cosine([], []) == 0.0 and me.cosine([1, 2], [1]) == 0.0


@pytest.mark.parametrize("url", ["https://example.com", "http://localhost.example.com",
                                 "http://127.0.0.1.example.com", "http://127.0.0.1@example.com",
                                 "http://user@localhost:11434", "https://127.0.0.1:11434", "http://[::1"])
def test_only_this_pc_is_accepted(monkeypatch, url):
    monkeypatch.setenv("ARVEX_MEMORY_EMBED_MODEL", "nomic-embed-text")
    monkeypatch.setenv("ARVEX_MEMORY_EMBED_URL", url)
    assert me.scorer_from_env() is None


@pytest.mark.parametrize("url", ["", "http://127.0.0.1:11434", "http://localhost:11434", "http://[::1]:11434"])
def test_off_by_default_and_on_for_this_pc(monkeypatch, url):
    monkeypatch.delenv("ARVEX_MEMORY_EMBED_MODEL", raising=False)
    assert me.scorer_from_env() is None
    monkeypatch.setenv("ARVEX_MEMORY_EMBED_MODEL", "nomic-embed-text")
    monkeypatch.setenv("ARVEX_MEMORY_EMBED_URL", url)
    meaning = me.scorer_from_env()
    assert isinstance(meaning, me.MeaningScorer)
    meaning.close()


def test_the_ollama_embedder_posts_the_text_to_this_pc(monkeypatch):
    sent = {}

    class Answer:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"embedding": [0.1, 0.2]}).encode()

    class Opener:
        def open(self, request, timeout):
            sent.update(url=request.full_url, body=json.loads(request.data), timeout=timeout)
            return Answer()

    monkeypatch.setattr(me, "_OPENER", Opener())
    assert me.OllamaEmbedder("nomic-embed-text")("hello") == [0.1, 0.2]
    assert sent == {"url": "http://127.0.0.1:11434/api/embeddings",
                    "body": {"model": "nomic-embed-text", "prompt": "hello"}, "timeout": me.TIMEOUT_SECONDS}


def test_the_request_skips_any_proxy_and_redirect(monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.example:3128")

    def proxied(opener):
        return [h for h in opener.handlers if isinstance(h, urllib.request.ProxyHandler)]

    assert proxied(urllib.request.build_opener())  # a plain opener would send the text to the proxy
    assert not proxied(me._direct_opener())  # an empty ProxyHandler isn't even added: no proxy at all
    request = urllib.request.Request("http://127.0.0.1:11434/api/embeddings")
    assert me._NoRedirect().redirect_request(request, None, 302, "Found", {}, "http://example.com/") is None
