"""Pin the face's clock by voice or K, remembered across restarts (#697)."""

from types import SimpleNamespace

import pytest

from arvex.assistant import Assistant
from arvex.selfstate import SelfState
from arvex.skills import SkillContext, discover
from arvex.skills.captions import captions_command
from arvex.skills.clock import (
    SAID_ALREADY_OFF,
    SAID_ALREADY_ON,
    SAID_OFF,
    SAID_ON,
    ClockSetting,
    ClockSkill,
    clock_command,
)
from arvex.tools import ToolContext

from .fakes import FakeBrain, FakeSynth, RecordingHub
from .test_assistant import running, wait_for  # noqa: F401  (running is a fixture)


@pytest.mark.parametrize("text", ["show the clock", "keep the clock on screen", "pin the clock",
                                  "ARVEX, pin the clock please", "Can you show the clock?", "clock on"])
def test_on_phrases(text):
    assert clock_command(text) is True


@pytest.mark.parametrize("text", ["hide the clock", "clock off", "Clock off.", "unpin the clock",
                                  "turn the clock off"])
def test_off_phrases(text):
    assert clock_command(text) is False


@pytest.mark.parametrize("text", ["what's the time?", "what time is it?", "set an alarm clock", "the clock is wrong",
                                  "show me the time", "turn off the alarm clock", "wake me at 7 o'clock", "",
                                  "don't show the clock", "do not pin the clock", "never show the clock",
                                  "please don't hide the clock",
                                  "keep the clock on screen while I work on the slides this afternoon please"])
def test_not_clock_commands(text):
    assert clock_command(text) is None


def test_clock_phrases_are_not_captions_commands():
    for text in ("show the clock", "keep the clock on screen", "hide the clock", "clock off"):
        assert captions_command(text) is None


def test_off_by_default_and_the_setting_survives_a_restart(tmp_path):
    path = tmp_path / "clock.json"
    setting = ClockSetting(path)
    assert setting.on is False
    assert setting.set(True)
    assert not setting.set(True)  # already on
    assert ClockSetting(path).on is True


@pytest.mark.parametrize("content", ["{not json", '{"on": "yes"}', "[true]", ""])
def test_a_broken_saved_file_falls_back_to_off(tmp_path, content):
    path = tmp_path / "clock.json"
    path.write_text(content, encoding="utf-8")
    assert ClockSetting(path).on is False


def test_found_with_the_other_skills_and_saved_next_to_the_database(tmp_path):
    assert ClockSkill in discover()
    skill = ClockSkill()
    assert skill.setup(SkillContext(settings=SimpleNamespace(db_path=tmp_path / "arvex.db")))
    assert skill.setting.saved_path == tmp_path / "clock.json"
    assert [t.name for t in skill.tools()] == ["set_clock"]


def start(running, tmp_path, state=None):  # noqa: F811
    hub, brain = RecordingHub(), FakeBrain()
    skill = ClockSkill(ClockSetting(tmp_path / "clock.json"))
    ctx = SkillContext(hub=hub)
    skill.setup(ctx)
    assistant = running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0, self_state=state,
                                  skills=[skill], skill_context=ctx))
    return hub, brain, skill, assistant


def final_replies(hub):
    return [m["text"] for m in hub.of_type("transcript") if m["role"] == "assistant" and m["final"]]


async def test_pin_the_clock_by_voice_tells_the_face_and_saves(running, tmp_path):  # noqa: F811
    state = SelfState()
    hub, brain, skill, assistant = start(running, tmp_path, state)
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("Pin the clock")
    await wait_for(lambda: hub.of_type("clock"))
    await wait_for(lambda: hub.states()[-1] == "idle" and len(hub.states()) > 1)
    assert hub.of_type("clock")[-1] == {"type": "clock", "on": True}
    assert brain.prompts == []
    assert ClockSetting(tmp_path / "clock.json").on is True
    assert final_replies(hub)[-1] == SAID_ON


async def test_hide_when_already_off_says_so(running, tmp_path):  # noqa: F811
    hub, brain, skill, assistant = start(running, tmp_path)
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("hide the clock")
    await wait_for(lambda: hub.states()[-1] == "idle" and len(hub.states()) > 1)
    assert final_replies(hub)[-1] == SAID_ALREADY_OFF
    assert brain.prompts == []


async def test_what_time_is_it_still_goes_to_claude(running, tmp_path):  # noqa: F811
    hub, brain, skill, assistant = start(running, tmp_path)
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("what time is it?")
    await wait_for(lambda: brain.prompts)
    assert hub.of_type("clock") == []
    assert skill.setting.on is False


async def test_k_key_saves_and_a_new_face_is_told(tmp_path):
    hub = RecordingHub()
    skill = ClockSkill(ClockSetting(tmp_path / "clock.json"))
    skill.setup(SkillContext(hub=hub))
    await hub.handle_message({"type": "clock", "on": True})  # K on the face
    assert ClockSetting(tmp_path / "clock.json").on is True
    hub.sent.clear()
    await hub.handle_message({"type": "face_shown", "face": "contour"})  # a face connects
    assert hub.of_type("clock") == [{"type": "clock", "on": True}]
    await hub.handle_message({"type": "clock", "on": "no"})  # not a bool: ignored
    assert ClockSetting(tmp_path / "clock.json").on is True


async def test_claude_can_switch_the_clock_with_its_tool(tmp_path):
    hub = RecordingHub()
    skill = ClockSkill(ClockSetting(tmp_path / "clock.json"))
    skill.setup(SkillContext(hub=hub))
    tool = skill.tools()[0]
    assert (await tool.run({"on": True}, ToolContext())).text == SAID_ON
    assert (await tool.run({"on": True}, ToolContext())).text == SAID_ALREADY_ON
    assert (await tool.run({"on": False}, ToolContext())).text == SAID_OFF
    assert hub.of_type("clock")[-1]["on"] is False
