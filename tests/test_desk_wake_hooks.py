"""Desk up on wake and down on sleep (#1666), through the real sleep and wake hooks of the assistant."""

import asyncio
from types import SimpleNamespace

import pytest

from arvex.assistant import Assistant
from arvex.skills._desk_bridge import PRESET_MS
from arvex.skills._desk_wake import DeskAuto, DeskAutoSettings, desk_auto_of
from arvex.skills.desk import DeskSkill
from arvex.skills.desk_wake import DeskAutoSkill
from arvex.tools.policy import ToolPolicy, deny_all

from .desk_wake_kit import FakeBridge, Nap, noop
from .fakes import FakeBrain, FakeSynth, RecordingHub


async def wait_for(check, timeout=3.0):
    async def poll():
        while not check():
            await asyncio.sleep(0.01)

    await asyncio.wait_for(poll(), timeout)  # asyncio.timeout needs 3.11; CI also runs 3.10


@pytest.fixture
def running():
    tasks = []

    def start(assistant):
        tasks.append(asyncio.create_task(assistant.run()))
        return assistant

    yield start
    for task in tasks:
        task.cancel()


async def test_goodnight_lowers_and_the_next_wake_raises_the_desk(running, tmp_path):
    skill = DeskAutoSkill(settings_file=tmp_path / "desk_wake.json")
    bridge = FakeBridge()
    desk = DeskSkill(bridge, sleep=Nap())
    hub, brain = RecordingHub(), FakeBrain()
    assistant = running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0, skills=[skill, desk]))
    skill.setup(assistant.skill_context)
    desk.setup(assistant.skill_context)
    brain.policy, brain.pause, brain.confirm = ToolPolicy(), SimpleNamespace(paused=False), deny_all
    skill.settings.wake = skill.settings.sleep = True
    assert desk_auto_of(assistant.skills) is skill.mover
    assistant.ask("go to sleep")
    m1, m4 = [("m1", PRESET_MS)] * 2, [("m4", PRESET_MS)] * 2  # a wake tap and the preset tap (#1945)
    await wait_for(lambda: bridge.presses == m1)
    assistant.ask("what time is it")
    await wait_for(lambda: bridge.presses == m1 + m4 and brain.prompts == ["what time is it"])


def test_a_mover_with_no_desk_skill_is_not_found():
    assert desk_auto_of([SimpleNamespace(name="desk_wake", mover=None)]) is None
    assert DeskAuto(DeskAutoSettings(), lambda: None, noop).rise() is None
