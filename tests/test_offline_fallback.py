"""#170: after Claude fails, the backup answers straight away for a while, then Claude is tried again."""

import datetime as dt

import anthropic
import httpx2

from arvex.brain import RETRY_CLAUDE_KEY_SECONDS, RETRY_CLAUDE_SECONDS, SAID_BOTH_DOWN, SAID_CLAUDE_DOWN, Brain
from arvex.providers import ProviderError

from .fakes import FakeClient, FakeStream
from .test_providers import FakeProvider

NOW = dt.datetime(2026, 10, 28, 9, 30)
REQUEST = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


async def say(brain, text):
    return "".join([p async for p in brain.reply(text, now=NOW)]).strip()


def make(first_error, backup):
    client = FakeClient([FakeStream([], error=first_error), ["Claude is back."]])
    brain = Brain(client, model="m", backup=backup)
    brain.monotonic = clock = Clock()
    return brain, client, clock


async def test_offline_the_backup_answers_without_waiting_on_claude_then_claude_is_tried_again():
    backup = FakeProvider("One.", "Two.")
    brain, client, clock = make(anthropic.APIConnectionError(request=REQUEST), backup)
    assert await say(brain, "Hi") == SAID_CLAUDE_DOWN + "One."
    assert await say(brain, "Again") == "Two."  # straight to the backup: Claude isn't asked
    assert len(client.requests) == 1
    clock.now += RETRY_CLAUDE_SECONDS + 1
    assert await say(brain, "Now?") == "Claude is back."
    assert len(client.requests) == 2


async def test_a_refused_key_waits_longer_before_trying_claude_again():
    error = anthropic.APIStatusError("bad key", response=httpx2.Response(401, request=REQUEST), body=None)
    backup = FakeProvider("One.", "Two.")
    brain, client, clock = make(error, backup)
    await say(brain, "Hi")
    clock.now += RETRY_CLAUDE_SECONDS + 1
    assert await say(brain, "Again") == "Two."
    assert len(client.requests) == 1
    clock.now += RETRY_CLAUDE_KEY_SECONDS
    assert await say(brain, "Now?") == "Claude is back."


async def test_both_down_says_so():
    class FailsSecondTime(FakeProvider):
        async def stream(self, system, messages, max_tokens=1024):
            if self.calls:
                self.calls.append((system, messages))
                raise ProviderError("down")
            async for piece in super().stream(system, messages, max_tokens):
                yield piece

    brain, _, _ = make(anthropic.APIConnectionError(request=REQUEST), FailsSecondTime("One."))
    await say(brain, "Hi")
    assert await say(brain, "Again") == SAID_BOTH_DOWN


async def test_guests_and_turned_off_free_models_still_go_to_claude():
    from arvex.sources import switches
    from arvex.usage import FREE

    backup = FakeProvider("One.")
    brain, client, clock = make(anthropic.APIConnectionError(request=REQUEST), backup)
    await say(brain, "Hi")
    switches().set(FREE, False)
    assert await say(brain, "Again") == "Claude is back."
    assert len(client.requests) == 2
