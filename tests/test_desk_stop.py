"""A desk stop goes ahead of everything (#1664): before the heard check, the skills and Claude, during a cut-in,
from the Stop button and the kill switch. A plain "stop" outside the 10 s window behaves as it always did."""

import asyncio
import time
from types import SimpleNamespace

import pytest

from arvex.assistant import Assistant, Event
from arvex.assistant_parts import urgent
from arvex.skills import Skill, SkillContext
from arvex.skills.desk import STOP_WINDOW, STOPPED, UNREACHABLE, DeskSkill
from arvex.tools.policy import ToolPolicy, deny_all

from .fakes import FakeBrain, FakeSynth, RecordingHub
from .test_assistant import running, wait_for  # noqa: F401  (running is a fixture)
from .test_skill_desk import FakeBridge


@pytest.fixture(autouse=True)
def _no_preset_gap(monkeypatch):
    """The real assistant sleeps for real: no 1 s gap between a preset's two presses (timed in test_skill_desk)."""
    monkeypatch.setattr("arvex.skills._desk_bridge.PRESET_GAP", 0.0)


class GatedBrain(FakeBrain):
    """A fake brain with the gate the desk skill goes through."""

    def __init__(self):
        super().__init__("Once upon a time.")
        self.policy, self.confirm, self.pause = ToolPolicy(), deny_all, SimpleNamespace(paused=False)


def start(running, ok=True, hang=False):  # noqa: F811
    hub, brain, bridge = RecordingHub(), GatedBrain(), FakeBridge(ok, hang)
    ctx = SkillContext(hub=hub)
    skill = DeskSkill(bridge)
    skill.setup(ctx)
    assistant = running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0, skills=[skill], skill_context=ctx))
    ctx.assistant = assistant
    return hub, brain, bridge, skill, assistant


def said(hub):
    return [m["text"] for m in hub.of_type("transcript") if m["role"] == "assistant" and m["final"]]


async def ask(hub, assistant, text, replies):
    await wait_for(lambda: hub.states()[-1:] == ["idle"])
    assistant.ask(text)
    await wait_for(lambda: len(said(hub)) >= replies and hub.states()[-1] == "idle")


async def test_desk_up_then_stop_calls_stop_before_the_heard_check_and_claude(running):  # noqa: F811
    hub, brain, bridge, skill, assistant = start(running)
    await ask(hub, assistant, "desk up", 1)
    checked = []
    real_check = assistant._check_heard

    async def check(text, confidence):
        checked.append(text)
        return await real_check(text, confidence)

    assistant._check_heard = check
    await ask(hub, assistant, "stop", 2)
    assert bridge.presses == [("up", 1000)] and bridge.stops == 1
    assert said(hub) == ["Desk up.", STOPPED]
    assert checked == [] and brain.prompts == []


async def test_a_plain_stop_outside_the_window_leaves_the_desk_alone(running):  # noqa: F811
    hub, brain, bridge, skill, assistant = start(running)
    await ask(hub, assistant, "desk up", 1)
    skill._last_press = time.monotonic() - STOP_WINDOW - 1
    await ask(hub, assistant, "stop", 2)
    assert bridge.stops == 0 and brain.prompts == ["stop"]  # as before #1664: typed "stop" reaches the brain


async def test_a_plain_stop_with_no_desk_command_leaves_the_desk_alone(running):  # noqa: F811
    hub, brain, bridge, skill, assistant = start(running)
    await ask(hub, assistant, "stop", 1)
    assert bridge.stops == 0 and bridge.presses == [] and brain.prompts == ["stop"]


async def test_desk_stop_works_at_any_time_and_says_when_the_bridge_is_down(running):  # noqa: F811
    hub, brain, bridge, skill, assistant = start(running, ok=False)
    await ask(hub, assistant, "desk stop", 1)
    assert bridge.stops == 1 and said(hub) == [UNREACHABLE] and brain.prompts == []


async def test_stop_said_over_arvex_stops_the_desk(running):  # noqa: F811
    hub, brain, bridge, skill, assistant = start(running)
    skill._last_press = time.monotonic()
    real_respond, calls = assistant._respond, []

    async def respond(text, *args, **kwargs):
        calls.append(text)
        return Event("barge") if len(calls) == 1 else await real_respond(text, *args, **kwargs)

    async def hear(timeout, **kwargs):
        return SimpleNamespace(text="stop", reason="")

    assistant._respond, assistant._hear = respond, hear
    await ask(hub, assistant, "tell me a story", 1)
    assert bridge.stops == 1 and said(hub) == [STOPPED] and brain.prompts == []


async def test_arvex_stop_over_arvex_stops_the_desk(running):  # noqa: F811
    hub, brain, bridge, skill, assistant = start(running)
    skill._last_press = time.monotonic()
    real_respond, calls = assistant._respond, []

    async def respond(text, *args, **kwargs):
        calls.append(text)
        return Event("wake", "stop") if len(calls) == 1 else await real_respond(text, *args, **kwargs)

    assistant._respond = respond
    await ask(hub, assistant, "tell me a story", 1)
    assert bridge.stops == 1 and said(hub) == [STOPPED]


async def test_the_face_stop_button_stops_the_desk_at_once(running):  # noqa: F811
    hub, brain, bridge, skill, assistant = start(running)
    await ask(hub, assistant, "desk to standing", 1)
    await assistant._on_ui_message({"type": "stop"})
    await wait_for(lambda: bridge.stops == 1)


async def test_the_kill_switch_stops_the_desk_and_pauses_tools(running):  # noqa: F811
    hub, brain, bridge, skill, assistant = start(running)
    await ask(hub, assistant, "desk down", 1)
    await ask(hub, assistant, "emergency stop", 2)
    assert bridge.stops == 1 and assistant.pause.paused


async def test_a_desk_stop_that_hangs_goes_on_with_the_turn_and_is_sent_once(running, monkeypatch):  # noqa: F811
    monkeypatch.setattr(urgent, "URGENT_TIMEOUT", 0.05)
    hub, brain, bridge, skill, assistant = start(running, hang=True)
    await ask(hub, assistant, "desk stop", 1)
    assert said(hub) == [UNREACHABLE] and bridge.stops == 1 and brain.prompts == []


async def test_a_hung_stop_after_a_barge_in_is_sent_once(running, monkeypatch):  # noqa: F811
    monkeypatch.setattr(urgent, "URGENT_TIMEOUT", 0.05)
    hub, brain, bridge, skill, assistant = start(running, hang=True)
    real_respond, calls = assistant._respond, []

    async def respond(text, *args, **kwargs):
        calls.append(text)
        return Event("barge") if len(calls) == 1 else await real_respond(text, *args, **kwargs)

    async def hear(timeout, **kwargs):
        return SimpleNamespace(text="stop the desk going down", reason="")

    assistant._respond, assistant._hear = respond, hear
    await ask(hub, assistant, "tell me a story", 1)
    assert bridge.stops == 1 and said(hub) == [UNREACHABLE] and brain.prompts == []


async def test_the_kill_switch_cancels_jobs_while_a_hung_desk_stop_waits(running, monkeypatch):  # noqa: F811
    monkeypatch.setattr(urgent, "URGENT_TIMEOUT", 5)
    hub, brain, bridge, skill, assistant = start(running, hang=True)
    skill._last_press = time.monotonic()
    cancelled = []

    async def cancel_all():
        cancelled.append(bridge.stops)
        return 0

    assistant.jobs = SimpleNamespace(cancel_all=cancel_all)
    task = asyncio.create_task(assistant._stop_everything())
    await wait_for(lambda: cancelled and bridge.stops == 1)  # jobs cancelled while the desk's /stop still waits
    assert assistant.pause.paused and not task.done()
    bridge.answer.set()
    await task
    assert bridge.stops == 1


class Hangs(Skill):
    name = "hangs"

    async def stop_now(self, text):
        await asyncio.sleep(3600)


class Breaks(Skill):
    name = "breaks"

    async def stop_now(self, text):
        raise RuntimeError("boom")


async def test_a_skill_that_hangs_or_raises_never_blocks_the_desk_stop(monkeypatch):
    monkeypatch.setattr(urgent, "URGENT_TIMEOUT", 0.05)
    bridge = FakeBridge()
    skill = DeskSkill(bridge)
    skill.setup(SkillContext())
    assert await Host([Hangs(), Breaks(), skill])._urgent_stop("desk stop") == STOPPED
    assert bridge.stops == 1


async def test_skills_with_no_stop_say_nothing():
    assert await Host([Skill()])._urgent_stop("stop") is None


class Host(urgent.UrgentStopMixin):
    def __init__(self, skills):
        self.skills = skills
