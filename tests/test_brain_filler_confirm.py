"""The tool filler with the real brain and assistant (#1962): it comes at 0.5 s by default and is never spoken once
a confirmation question has started, even when the brain says it while the question waits for an answer."""

import logging

import pytest

from arvex.assistant import Assistant
from arvex.brain import TOOL_FILLERS, Brain
from arvex.config import Settings
from arvex.tools import Tier, ToolRegistry, ToolResult

from .fakes import FakeClient, FakeMic, FakeSynth, FakeTranscriber, RecordingHub, tool_round, tool_use
from .test_assistant import FAST_VAD, running, wait_for  # noqa: F401  (running is a fixture)
from .test_tools import Echo


@pytest.fixture(autouse=True)
def no_echo_guard(monkeypatch):
    monkeypatch.setattr("arvex.assistant.UNMUTE_GUARD_SECONDS", 0.0)  # the fake mic has no echo


class Send(Echo):
    """Safe until it runs, then asks for its own yes (ToolContext.confirm, #893). A tool that asks first gets no
    filler at all since #1963 (tests/test_brain_filler_asks_1963.py), so this is the case the assistant still drops."""

    name = "send_text"
    tier = Tier.SAFE

    async def run(self, args, ctx):
        if not await ctx.confirm(Tier.CONFIRM, {"describe": "Text Dilshan that the build has finished"}):
            return ToolResult("not sent")
        return await super().run(args, ctx)


class Recorded(Brain):
    """The real brain, noting each piece it hands on and whether a confirmation was open at that moment."""

    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.said: list[tuple[str, bool]] = []
        self.assistant = None

    async def reply(self, *args, **kw):
        async for piece in super().reply(*args, **kw):
            self.said.append((piece.strip(), self.assistant._confirm_events is not None))
            yield piece


def test_the_default_filler_delay_is_half_a_second(tmp_path):
    assert Settings.from_env(tmp_path / "none.env").tool_filler_delay == 0.5
    assert Brain(None, model="x").tool_filler_delay == 0.5


async def test_a_filler_said_during_the_question_is_never_spoken(running, caplog):  # noqa: F811
    caplog.set_level(logging.DEBUG, logger="arvex.assistant")
    send = Send()
    registry = ToolRegistry()
    registry.register(send)
    client = FakeClient([tool_round(tool_use("t1", "send_text", word="done")), ["Sent."]])
    brain = Recorded(client, model="claude-opus-5-5", tools=registry, web_search=False)  # the default 0.5 s
    hub, mic, synth = RecordingHub(), FakeMic(), FakeSynth()
    assistant = running(Assistant(hub, brain, synth, FakeTranscriber(["Yes, go ahead."]), mic,
                                  segmenter_config=FAST_VAD, follow_up_seconds=0))
    brain.confirm, brain.assistant = assistant.confirm_tool, assistant
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("send it")
    await wait_for(lambda: hub.state == "listening")  # the question was asked; the window is open
    await wait_for(lambda: any(text in TOOL_FILLERS for text, _ in brain.said))  # the brain's filler came
    assert all(asking for text, asking in brain.said if text in TOOL_FILLERS)  # ...while the question waited
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: send.calls)
    await wait_for(lambda: hub.state == "idle")
    assert synth.texts[-1] == "Sent."
    assert not set(synth.texts) & set(TOOL_FILLERS)
    messages = [r.getMessage() for r in caplog.records]
    timing = next(m for m in messages if m.startswith("Turn timing"))
    assert timing.endswith(", calls 1")  # the question was the first voice, during the first call
    assert any(m.startswith("Claude calls this turn: claude ") and m.endswith(", calls 2") for m in messages)
    dropped = [m for m in messages if m.startswith("Dropped ")]
    assert dropped and not any(text in m for m in dropped for text in TOOL_FILLERS)  # a count, never the words
