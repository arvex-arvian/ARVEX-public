"""Hide and show captions by voice, remembered across restarts (#510)."""

from types import SimpleNamespace

import pytest

from arvex.assistant import Assistant
from arvex.selfstate import SelfState
from arvex.skills import SkillContext, discover
from arvex.skills.captions import SAID_ALREADY_ON, SAID_OFF, CaptionSetting, CaptionsSkill, captions_command
from arvex.tools import ToolContext

from .fakes import FakeBrain, FakeSynth, RecordingHub
from .test_assistant import running, wait_for  # noqa: F401  (running is a fixture)


@pytest.mark.parametrize("text", ["hide captions", "Turn off captions.", "captions off", "hide subtitles",
                                  "turn off subtitles", "hide the text", "no text on screen",
                                  "stop showing what I say", "ARVEX, hide the captions please"])
def test_hide_phrases(text):
    assert captions_command(text) is False


@pytest.mark.parametrize("text", ["show captions", "turn on captions", "captions on", "show subtitles",
                                  "bring the text back", "show the text", "Can you show captions?"])
def test_show_phrases(text):
    assert captions_command(text) is True


@pytest.mark.parametrize("text", ["what are captions?", "do you have subtitles?", "What time is it?",
                                  "turn off the lights", "show me the weather", "",
                                  "can you read the text on screen and tell me what it says out loud for me"])
def test_not_captions_commands(text):
    assert captions_command(text) is None


def test_setting_survives_a_restart(tmp_path):
    path = tmp_path / "captions.json"
    setting = CaptionSetting(path)
    assert setting.on
    assert setting.set(False)
    assert not setting.set(False)  # already off
    assert CaptionSetting(path).on is False


def test_a_broken_saved_file_falls_back_to_on(tmp_path):
    path = tmp_path / "captions.json"
    path.write_text("{not json", encoding="utf-8")
    assert CaptionSetting(path).on


def test_found_with_the_other_skills_and_saved_next_to_the_database(tmp_path):
    assert CaptionsSkill in discover()
    skill = CaptionsSkill()
    assert skill.setup(SkillContext(settings=SimpleNamespace(db_path=tmp_path / "arvex.db")))
    assert skill.setting.saved_path == tmp_path / "captions.json"
    assert [t.name for t in skill.tools()] == ["set_captions"]


def start(running, tmp_path, state=None):  # noqa: F811
    hub, brain = RecordingHub(), FakeBrain()
    skill = CaptionsSkill(CaptionSetting(tmp_path / "captions.json"))
    ctx = SkillContext(hub=hub)
    skill.setup(ctx)
    assistant = running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0, self_state=state,
                                  skills=[skill], skill_context=ctx))
    return hub, brain, skill, assistant


def final_replies(hub):
    return [m["text"] for m in hub.of_type("transcript") if m["role"] == "assistant" and m["final"]]


async def test_hide_captions_by_voice_tells_the_face_and_saves(running, tmp_path):  # noqa: F811
    state = SelfState()
    hub, brain, skill, assistant = start(running, tmp_path, state)
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("Hide captions")
    await wait_for(lambda: hub.of_type("captions"))
    await wait_for(lambda: hub.states()[-1] == "idle" and len(hub.states()) > 1)
    assert hub.of_type("captions")[-1]["on"] is False
    assert brain.prompts == []
    assert CaptionSetting(tmp_path / "captions.json").on is False
    assert "captions under the face" in state.block().split("Off:")[1]
    assert final_replies(hub)[-1] == SAID_OFF


async def test_show_when_already_on_says_so(running, tmp_path):  # noqa: F811
    hub, brain, skill, assistant = start(running, tmp_path)
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("show captions")
    await wait_for(lambda: hub.states()[-1] == "idle" and len(hub.states()) > 1)
    assert final_replies(hub)[-1] == SAID_ALREADY_ON


async def test_t_key_saves_and_a_new_face_is_told(tmp_path):
    hub = RecordingHub()
    skill = CaptionsSkill(CaptionSetting(tmp_path / "captions.json"))
    skill.setup(SkillContext(hub=hub))
    await hub.handle_message({"type": "captions", "on": False})  # T on the face
    assert CaptionSetting(tmp_path / "captions.json").on is False
    hub.sent.clear()
    await hub.handle_message({"type": "face_shown", "face": "contour"})  # a face connects
    assert hub.of_type("captions") == [{"type": "captions", "on": False}]
    await hub.handle_message({"type": "captions", "on": "no"})  # not a bool: ignored
    assert CaptionSetting(tmp_path / "captions.json").on is False


async def test_claude_can_switch_captions_with_its_tool(tmp_path):
    hub = RecordingHub()
    skill = CaptionsSkill(CaptionSetting(tmp_path / "captions.json"))
    skill.setup(SkillContext(hub=hub))
    tool = skill.tools()[0]
    result = await tool.run({"on": False}, ToolContext())
    assert result.text == SAID_OFF and not skill.setting.on
    assert hub.of_type("captions")[-1]["on"] is False
