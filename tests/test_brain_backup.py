"""#218: ARVEX with no Claude key, and the backup brain when Claude is down. Fake Claude and a fake backup."""

import datetime as dt

import anthropic
import httpx2
import pytest

from arvex import main as arvex_main
from arvex.brain import SAID_CLAUDE_DOWN, SAID_NO_KEY, Brain, claude_unavailable
from arvex.providers import ProviderError

from .fakes import FakeClient, FakeStream
from .test_providers import FakeProvider

NOW = dt.datetime(2026, 10, 28, 9, 30)
REQUEST = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


def status_error(code, message="error"):
    return anthropic.APIStatusError(message, response=httpx2.Response(code, request=REQUEST), body=None)


def connection_error():
    return anthropic.APIConnectionError(request=REQUEST)


async def collect(brain, text, **kw):
    return "".join([p async for p in brain.reply(text, now=NOW, **kw)]).strip()


# ---------------------------------------------------------------- no key


async def test_no_key_and_a_backup_the_backup_answers_without_a_notice():
    backup = FakeProvider("Hello.")
    brain = Brain(None, model="m", backup=backup)
    assert await collect(brain, "Hi") == "Hello."
    assert brain.history[-1] == {"role": "assistant", "content": "Hello."}


async def test_no_key_and_no_backup_says_so():
    assert await collect(Brain(None, model="m"), "Hi") == SAID_NO_KEY


async def test_no_key_and_a_failing_backup_says_so():
    brain = Brain(None, model="m", backup=FakeProvider(error=ProviderError("down")))
    assert await collect(brain, "Hi") == SAID_NO_KEY


async def test_no_key_guests_get_no_backup():
    backup = FakeProvider("Hello.")
    assert await collect(Brain(None, model="m", backup=backup), "Hi", guest=True) == SAID_NO_KEY
    assert backup.calls == []


def test_main_starts_without_a_key_only_with_a_backup(monkeypatch, caplog):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.setattr(arvex_main, "backup_from_env", lambda: None)
    started = []
    monkeypatch.setattr(arvex_main.asyncio, "run", lambda coro: (started.append(1), coro.close()))
    monkeypatch.setattr(arvex_main, "print_banner", lambda *a: None)
    monkeypatch.setattr(arvex_main, "watch_exit", lambda *a: None)
    monkeypatch.setattr("sys.argv", ["arvex"])
    assert arvex_main.main() == 1 and started == []
    monkeypatch.setattr(arvex_main, "backup_from_env", lambda: FakeProvider("x"))
    assert arvex_main.main() == 0 and started == [1]
    assert "backup brain answers" in caplog.text


# ---------------------------------------------------------------- Claude down


@pytest.mark.parametrize("exc", [connection_error(), status_error(529), status_error(500), status_error(401),
                                 status_error(429), status_error(400, "Your credit balance is too low")])
def test_errors_that_mean_claude_is_unavailable(exc):
    assert claude_unavailable(exc)


@pytest.mark.parametrize("exc", [status_error(400, "messages: bad shape"), status_error(404), ValueError("x")])
def test_errors_that_are_our_own_mistake(exc):
    assert not claude_unavailable(exc)


async def test_claude_down_the_backup_answers_with_a_notice_once_an_hour():
    client = FakeClient([FakeStream([], error=connection_error()), FakeStream([], error=status_error(529))])
    backup = FakeProvider("Four.", "Five.")
    brain = Brain(client, model="m", backup=backup)
    assert await collect(brain, "Two plus two?") == SAID_CLAUDE_DOWN.strip() + " Four."
    brain._claude_retry_at = 0.0  # as if the #170 retry wait was over, so Claude is tried again
    assert await collect(brain, "Plus one?") == "Five."
    assert len(client.requests) == 2 and len(brain.history) == 4


async def test_claude_down_and_the_backup_fails_raises_claudes_error():
    client = FakeClient([FakeStream([], error=connection_error())])
    brain = Brain(client, model="m", backup=FakeProvider(error=ProviderError("down")))
    with pytest.raises(anthropic.APIConnectionError):
        await collect(brain, "Hi")


async def test_without_a_backup_claudes_error_is_raised_as_before():
    client = FakeClient([FakeStream([], error=connection_error())])
    with pytest.raises(anthropic.APIConnectionError):
        await collect(Brain(client, model="m"), "Hi")


async def test_a_failure_after_words_were_spoken_is_not_retried():
    client = FakeClient([FakeStream(["Half a "], error=connection_error())])
    backup = FakeProvider("Other.")
    with pytest.raises(anthropic.APIConnectionError):
        await collect(Brain(client, model="m", backup=backup), "Hi")
    assert backup.calls == []


async def test_a_bad_request_is_not_sent_to_the_backup():
    client = FakeClient([FakeStream([], error=status_error(400, "messages: bad shape"))])
    backup = FakeProvider("Other.")
    with pytest.raises(anthropic.APIStatusError):
        await collect(Brain(client, model="m", backup=backup), "Hi")
    assert backup.calls == []


async def test_guests_never_reach_the_backup_when_claude_is_down():
    client = FakeClient([FakeStream([], error=connection_error())])
    backup = FakeProvider("Other.")
    with pytest.raises(anthropic.APIConnectionError):
        await collect(Brain(client, model="m", backup=backup), "Hi", guest=True)
    assert backup.calls == []


async def test_turn_off_free_models_stops_the_backup_with_no_key_and_when_claude_is_down():
    """Review of #218: "turn off free models" (#963) holds on every backup path."""
    from arvex.sources import switches
    from arvex.usage import FREE

    switches().set(FREE, False)
    backup = FakeProvider("Hello.")
    assert await collect(Brain(None, model="m", backup=backup), "Hi") == SAID_NO_KEY
    brain = Brain(FakeClient([FakeStream([], error=connection_error())]), model="m", backup=backup)
    with pytest.raises(anthropic.APIConnectionError):
        await collect(brain, "Hi")
    assert backup.calls == []
