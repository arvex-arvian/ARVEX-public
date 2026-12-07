"""Which brain is talking, and the offline badge on the face (#40). Fake brains, the real Brain, a recording hub."""

from pathlib import Path

import anthropic
import pytest

from arvex.assistant import Assistant
from arvex.brain import SAID_BOTH_DOWN, Brain
from arvex.providers import ProviderError

from .fakes import FakeBrain, FakeClient, FakeStream, FakeSynth, RecordingHub
from .test_assistant import running, wait_for  # noqa: F401  (running is a fixture)
from .test_brain_backup import NOW, connection_error
from .test_local_ready import Holding
from .test_providers import FakeProvider

WEB = Path(__file__).resolve().parents[1] / "web"


class BrainThatSays(FakeBrain):
    def __init__(self, who, retry_at=0.0, now=100.0):
        super().__init__()
        self.who, self._claude_retry_at, self.clock = who, retry_at, now
        self.last_brain = ""

    def monotonic(self):
        return self.clock

    async def reply(self, text, *args, **kwargs):
        self.last_brain = self.who
        async for piece in super().reply(text, *args, **kwargs):
            yield piece


async def ask(running, brain):  # noqa: F811
    hub = RecordingHub()
    assistant = running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("what's the capital of France?")
    await wait_for(lambda: hub.of_type("brain") or (len(hub.states()) > 2 and hub.states()[-1] == "idle"))
    return hub.of_type("brain")


async def test_claude_answering_shows_claude(running):  # noqa: F811
    assert await ask(running, BrainThatSays("claude")) == [{"type": "brain", "who": "claude", "offline": False}]


async def test_the_local_brain_after_claude_failed_shows_offline(running):  # noqa: F811
    sent = await ask(running, BrainThatSays("backup", retry_at=160.0, now=100.0))
    assert sent == [{"type": "brain", "who": "backup", "offline": True}]


async def test_local_first_while_claude_is_fine_is_not_offline(running):  # noqa: F811
    assert await ask(running, BrainThatSays("local")) == [{"type": "brain", "who": "local", "offline": False}]


async def test_no_brain_no_badge_message(running):  # noqa: F811
    assert await ask(running, BrainThatSays("")) == []


def test_the_face_page_has_the_badge():
    assert '<script src="/static/brain-badge.js"></script>' in (WEB / "index.html").read_text(encoding="utf-8")
    assert 'case "brain"' in (WEB / "app-messages.js").read_text(encoding="utf-8")
    js = (WEB / "brain-badge.js").read_text(encoding="utf-8")
    assert "offline" in js and "Local brain" in js and "innerHTML" not in js  # text only, never markup


# ---------------------------------------------------------------- the real Brain sets last_brain


async def said_by(brain, text="what is the capital of France?"):
    "".join([p async for p in brain.reply(text, now=NOW)])
    return brain.last_brain


async def test_the_real_brain_names_claude_then_the_backup_when_claude_is_down():
    client = FakeClient([FakeStream(["Paris."]), FakeStream([], error=connection_error())])
    brain = Brain(client, model="m", backup=FakeProvider("Paris."))
    assert await said_by(brain) == "claude"
    assert await said_by(brain) == "backup" and brain.monotonic() < brain._claude_retry_at


async def test_the_real_brain_names_the_local_brain_when_it_answers_first():
    brain = Brain(FakeClient([]), model="m", backup=Holding("Paris."), local_first=True)
    assert await said_by(brain) == "local"
    await brain.close()


async def test_a_failing_backup_after_claude_failed_names_no_brain():
    brain = Brain(FakeClient([FakeStream([], error=connection_error())]), model="m",
                  backup=FakeProvider(error=ProviderError("down")))
    with pytest.raises(anthropic.APIConnectionError):
        await said_by(brain)
    assert brain.last_brain == ""  # not "claude" (set as the request started) and not "backup"


async def test_both_brains_down_inside_the_retry_window_names_no_brain():
    brain = Brain(FakeClient([]), model="m", backup=FakeProvider(error=ProviderError("down")))
    brain._claude_retry_at = brain.monotonic() + 60
    brain.last_brain = "backup"  # the last turn's answer
    out = "".join([p async for p in brain.reply("Hi", now=NOW)])
    assert out.strip() == SAID_BOTH_DOWN.strip() and brain.last_brain == ""


async def test_a_backup_that_sends_only_blanks_names_no_brain():
    brain = Brain(FakeClient([]), model="m", backup=FakeProvider(""))  # one " " piece, then nothing
    brain._claude_retry_at = brain.monotonic() + 60
    out = "".join([p async for p in brain.reply("Hi", now=NOW)])
    assert out.endswith(SAID_BOTH_DOWN) and brain.last_brain == ""  # the refusal is said, so no "backup"
