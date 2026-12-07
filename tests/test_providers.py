"""Brain providers (#167): a real aiohttp server on 127.0.0.1 plays the OpenAI-style brain, FakeClient plays
Claude. No internet, model or API key."""

import datetime as dt
import json
import logging
from types import SimpleNamespace

import pytest
from aiohttp import web

from arvex.brain import SAID_BACKUP, Brain
from arvex.providers import (
    CLAUDE,
    FREE_CLOUD,
    LOCAL,
    ClaudeProvider,
    OpenAICompatProvider,
    ProviderError,
    backup_from_env,
)
from arvex.providers.base import PRIVATE_ENV, check_messages
from arvex.spendcap import SpendCap
from arvex.usage import API, UsageLedger

from .fakes import FakeClient, FakeStream

TZ = dt.timezone(dt.timedelta(hours=11))
NOW = dt.datetime(2026, 10, 28, 9, 30)
SECRET_KEY = "gsk_test_not_a_real_key_123"


def sse(*pieces, done=True):
    lines = [f"data: {json.dumps({'choices': [{'delta': {'role': 'assistant'}}]})}"]
    lines += [f"data: {json.dumps({'choices': [{'delta': {'content': p}}]})}" for p in pieces]
    if done:
        lines.append("data: [DONE]")
    return ("\n\n".join(lines) + "\n\n").encode()


@pytest.fixture
async def brain_server():
    """An OpenAI-style server on 127.0.0.1. `state.reply` is what it streams; `state.requests` what it got."""
    state = SimpleNamespace(reply=sse("Hello ", "there."), status=200, requests=[], headers=[])

    async def chat(request):
        state.requests.append(await request.json())
        state.headers.append(dict(request.headers))
        if state.status != 200:
            return web.Response(status=state.status, text="nope")
        return web.Response(body=state.reply, content_type="text/event-stream")

    app = web.Application()
    app.router.add_post("/v1/chat/completions", chat)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    state.url = f"http://127.0.0.1:{port}/v1"
    yield state
    await runner.cleanup()


# ---------------------------------------------------------------- OpenAI-style brains


async def test_streams_a_reply(brain_server):
    provider = OpenAICompatProvider(brain_server.url, "qwen2.5:3b")
    pieces = [p async for p in provider.stream("Be brief.", [{"role": "user", "content": "Hi"}], 50)]
    assert pieces == ["Hello ", "there."]
    [body] = brain_server.requests
    assert body["model"] == "qwen2.5:3b" and body["stream"] is True and body["max_tokens"] == 50
    assert body["messages"] == [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "Hi"}]
    assert "Authorization" not in brain_server.headers[0]


async def test_key_is_sent_but_never_shown(brain_server, caplog):
    provider = OpenAICompatProvider(brain_server.url, "m", api_key=SECRET_KEY)
    assert await provider.complete("s", [{"role": "user", "content": "Hi"}]) == "Hello there."
    assert brain_server.headers[0]["Authorization"] == f"Bearer {SECRET_KEY}"
    assert SECRET_KEY not in repr(provider) and SECRET_KEY not in caplog.text


async def test_an_error_status_is_a_provider_error(brain_server):
    brain_server.status = 429
    with pytest.raises(ProviderError, match="429"):
        await OpenAICompatProvider(brain_server.url, "m").complete("s", [{"role": "user", "content": "secret"}])


async def test_a_bad_chunk_is_a_provider_error(brain_server):
    brain_server.reply = b"data: {not json\n\n"
    with pytest.raises(ProviderError, match="unknown format"):
        await OpenAICompatProvider(brain_server.url, "m").complete("s", [{"role": "user", "content": "Hi"}])


async def test_a_reply_without_done_still_ends(brain_server):
    brain_server.reply = sse("Fine.", done=False)
    provider = OpenAICompatProvider(brain_server.url, "m")
    assert await provider.complete("s", [{"role": "user", "content": "Hi"}]) == "Fine."


async def test_nothing_listening_is_a_provider_error():
    provider = OpenAICompatProvider("http://127.0.0.1:9/v1", "m")
    with pytest.raises(ProviderError, match="didn't answer"):
        await provider.complete("s", [{"role": "user", "content": "my secret"}])


@pytest.mark.parametrize("url, kind", [("http://127.0.0.1:11434/v1", LOCAL), ("http://localhost:1234/v1/", LOCAL),
                                       ("https://api.groq.com/openai/v1", FREE_CLOUD)])
def test_kind_comes_from_the_url(url, kind):
    provider = OpenAICompatProvider(url, "m")
    assert provider.kind == kind and not provider.base_url.endswith("/")


@pytest.mark.parametrize("url", ["http://api.groq.com/openai/v1", "ftp://127.0.0.1/v1", "https://user:pw@host/v1",
                                 "not a url"])
def test_unsafe_urls_are_refused(url):
    with pytest.raises(ValueError):
        OpenAICompatProvider(url, "m")


def test_free_cloud_gets_no_private_text_unless_allowed(monkeypatch):
    cloud = OpenAICompatProvider("https://api.groq.com/openai/v1", "m")
    local = OpenAICompatProvider("http://127.0.0.1:11434/v1", "m")
    monkeypatch.delenv(PRIVATE_ENV, raising=False)
    assert not cloud.private_ok and local.private_ok
    monkeypatch.setenv(PRIVATE_ENV, "true")
    assert cloud.private_ok


@pytest.mark.parametrize("messages", [[], [{"role": "assistant", "content": "x"}],
                                      [{"role": "user", "content": ["blocks"]}], [{"role": "system", "content": "x"}]])
def test_messages_are_plain_text_turns(messages):
    with pytest.raises(ValueError):
        check_messages(messages)


def test_backup_from_env(monkeypatch, caplog):
    for name in ("URL", "MODEL", "KEY"):
        monkeypatch.delenv(f"ARVEX_BACKUP_BRAIN_{name}", raising=False)
    assert backup_from_env() is None
    monkeypatch.setenv("ARVEX_BACKUP_BRAIN_URL", "http://127.0.0.1:11434/v1")
    with caplog.at_level(logging.WARNING):
        assert backup_from_env() is None
    assert "ARVEX_BACKUP_BRAIN_MODEL" in caplog.text
    monkeypatch.setenv("ARVEX_BACKUP_BRAIN_MODEL", "qwen2.5:3b")
    provider = backup_from_env()
    assert provider.kind == LOCAL and provider.model == "qwen2.5:3b"
    monkeypatch.setenv("ARVEX_BACKUP_BRAIN_URL", "http://example.com/v1")
    assert backup_from_env() is None


# ---------------------------------------------------------------- Claude as a provider


async def test_claude_provider_streams_and_records_cost(tmp_path):
    class Paid(FakeStream):
        async def get_final_message(self):
            usage = SimpleNamespace(input_tokens=100, output_tokens=10)
            return SimpleNamespace(stop_reason="end_turn", content=[], usage=usage)

    client = FakeClient([Paid(["Good ", "day."])])
    ledger = UsageLedger(tmp_path / "usage.jsonl")
    provider = ClaudeProvider(client, "claude-haiku-5-5", ledger=ledger)
    assert provider.kind == CLAUDE and provider.private_ok
    assert await provider.complete("Be brief.", [{"role": "user", "content": "Hi"}], 64) == "Good day."
    [request] = client.requests
    assert request["model"] == "claude-haiku-5-5" and request["max_tokens"] == 64 and "tools" not in request
    await ledger.flush()
    [entry] = ledger.read()
    assert entry["source"] == API and entry["kind"] == "work"


async def test_claude_provider_errors_hide_the_prompt():
    client = FakeClient([FakeStream(["x"], error=ConnectionError("lost while sending my secret"))])
    with pytest.raises(ProviderError) as info:
        await ClaudeProvider(client, "m").complete("s", [{"role": "user", "content": "my secret"}])
    assert "secret" not in str(info.value) and "ConnectionError" in str(info.value)


# ---------------------------------------------------------------- the brain's backup when Claude is over budget


class FakeProvider:
    def __init__(self, *replies, kind=LOCAL, private_ok=True, error=None):
        self.replies = list(replies)
        self.kind = kind
        self.name = "fake"
        self.private_ok = private_ok
        self.error = error
        self.calls = []

    async def stream(self, system, messages, max_tokens=1024):
        self.calls.append((system, messages))
        if self.error:
            raise self.error
        for word in self.replies.pop(0).split(" "):
            yield word + " "


def over_cap(tmp_path):
    ledger = UsageLedger(tmp_path / "usage.jsonl")
    ledger._write(ledger.build(source=API, kind="chat", model="m", cost_usd=11.0, now=NOW.replace(tzinfo=TZ)))
    return SpendCap(10, ledger, clock=lambda: NOW.replace(tzinfo=TZ))


async def collect(brain, text, **kw):
    return "".join([p async for p in brain.reply(text, now=NOW, **kw)]).strip()


async def test_over_the_cap_the_backup_answers(tmp_path):
    client = FakeClient([["Claude here."]])
    backup = FakeProvider("Four.", "Five.")
    brain = Brain(client, model="m", spend_cap=over_cap(tmp_path), backup=backup)
    brain.history = [{"role": "user", "content": "[earlier] two plus two?"}, {"role": "assistant", "content": [
        {"type": "text", "text": "Four, sir.", "cache_control": {"type": "ephemeral"}}]}]
    assert await collect(brain, "And again?") == SAID_BACKUP + "Four."
    assert await collect(brain, "Plus one?") == "Five."  # the notice is said once a month
    assert client.requests == []
    system, messages = backup.calls[0]
    assert "ARVEX" in system and "no tools" in system
    assert messages[:2] == [{"role": "user", "content": "[earlier] two plus two?"},
                            {"role": "assistant", "content": "Four, sir."}]
    assert messages[-1] == {"role": "user", "content": "And again?"}
    assert brain.history[-1] == {"role": "assistant", "content": "Five."}


async def test_a_free_cloud_backup_gets_only_the_question(tmp_path):
    b = FakeProvider("Sure.", kind=FREE_CLOUD, private_ok=False)
    brain = Brain(FakeClient(), model="m", spend_cap=over_cap(tmp_path), backup=b)
    brain.history = [{"role": "user", "content": "[x] my bank PIN is 1234"}, {"role": "assistant", "content": "Noted."}]
    await collect(brain, "What's the capital of France?")
    _, messages = b.calls[0]
    assert messages == [{"role": "user", "content": "What's the capital of France?"}]


async def test_a_failing_backup_says_the_cap_line(tmp_path, caplog):
    brain = Brain(FakeClient(), model="m", spend_cap=over_cap(tmp_path),
                  backup=FakeProvider(error=ProviderError("fake didn't answer (ClientError)")))
    with caplog.at_level(logging.WARNING):
        said = await collect(brain, "Hi")
    assert "Claude budget of $10" in said and brain.history == []
    assert "backup brain failed" in caplog.text


async def test_guests_never_get_the_backup(tmp_path):
    backup = FakeProvider("Hi.")
    brain = Brain(FakeClient(), model="m", spend_cap=over_cap(tmp_path), backup=backup)
    assert "Claude budget" in await collect(brain, "Hi", guest=True)
    assert backup.calls == []


async def test_under_the_cap_claude_answers_not_the_backup(tmp_path):
    backup = FakeProvider("Backup.")
    client = FakeClient([["Claude."]])
    brain = Brain(client, model="m", spend_cap=SpendCap(0), backup=backup)
    assert await collect(brain, "Hi") == "Claude."
    assert backup.calls == []


async def test_turn_off_free_models_stops_the_backup_over_the_cap(tmp_path):
    """Review of #167: "turn off free models" (#963) also stops the backup brain answering."""
    from arvex.sources import switches
    from arvex.spendcap import SAID_OVER, dollars
    from arvex.usage import FREE

    switches().set(FREE, False)
    backup = FakeProvider("Four.")
    brain = Brain(FakeClient([["Claude here."]]), model="m", spend_cap=over_cap(tmp_path), backup=backup)
    out = await collect(brain, "And again?")
    assert backup.calls == [] and out == SAID_OVER.format(cap=dollars(10))
