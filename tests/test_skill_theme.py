"""Screen-look themes by voice (#1239): the replies, the face message, saving, the tool and the selfstate line."""

import json
from types import SimpleNamespace

import pytest

from arvex import themes
from arvex.assistant import Assistant
from arvex.selfstate import SelfState
from arvex.skills import SkillContext, discover
from arvex.skills._theme_setting import ThemeSetting
from arvex.skills._theme_words import ThemeRequest
from arvex.skills.theme import SAID_ALREADY_OFF, SAID_OFF, ThemeSkill, spoken_list
from arvex.tools import ToolContext

from .fakes import FakeBrain, FakeSynth, RecordingHub
from .test_assistant import running, wait_for  # noqa: F401  (running is a fixture)

LIST = "I have blue and green, blue and purple, burgundy and gold, and white and rose."


def make(tmp_path, state=None):
    hub = RecordingHub()
    skill = ThemeSkill(ThemeSetting(tmp_path / "theme.json"))
    skill.setup(SkillContext(hub=hub, assistant=SimpleNamespace(self_state=state)))
    return hub, skill


def saved(tmp_path):
    return json.loads((tmp_path / "theme.json").read_text(encoding="utf-8"))


def test_found_with_the_other_skills_and_saved_next_to_the_database(tmp_path):
    assert ThemeSkill in discover()
    skill = ThemeSkill()
    assert skill.setup(SkillContext(settings=SimpleNamespace(db_path=tmp_path / "arvex.db")))
    assert skill.setting.saved_path == tmp_path / "theme.json"
    assert [t.name for t in skill.tools()] == ["set_theme"]
    assert skill.tools()[0].input_schema["properties"]["theme"]["enum"] == [
        "blue-green", "blue-purple", "burgundy-gold", "white-rose", "off"]


def test_the_list_names_every_theme_in_one_sentence():
    assert spoken_list() == LIST


async def test_a_theme_is_sent_to_the_face_saved_and_named(tmp_path):
    state = SelfState()
    hub, skill = make(tmp_path, state)
    said = await skill.run(skill.ctx, ThemeRequest("set", "burgundy-gold"))
    assert said == "Burgundy and gold theme on."
    assert hub.of_type("theme")[-1] == themes.message(themes.get("burgundy-gold"))
    assert saved(tmp_path) == {"theme": "burgundy-gold"}
    assert "Theme: Burgundy and gold." in state.lines()
    assert ThemeSetting(tmp_path / "theme.json").theme == themes.get("burgundy-gold")  # after a restart


async def test_the_same_theme_again_and_off_twice(tmp_path):
    hub, skill = make(tmp_path)
    await skill.run(skill.ctx, ThemeRequest("set", "blue-green"))
    hub.sent.clear()
    assert await skill.run(skill.ctx, ThemeRequest("set", "blue-green")) == "Already on blue and green."
    assert hub.of_type("theme") == []
    assert await skill.run(skill.ctx, ThemeRequest("off")) == SAID_OFF
    assert hub.of_type("theme") == [{"type": "theme", "name": None, "palette": None}]  # today's look exactly
    assert saved(tmp_path) == {"theme": None}
    assert await skill.run(skill.ctx, ThemeRequest("off")) == SAID_ALREADY_OFF


async def test_next_theme_goes_round_and_back_to_normal(tmp_path):
    hub, skill = make(tmp_path)
    said = [await skill.run(skill.ctx, ThemeRequest("next")) for _ in range(5)]
    assert said == ["Blue and green theme on.", "Blue and purple theme on.", "Burgundy and gold theme on.",
                    "White and rose theme on.", SAID_OFF]
    assert [m["name"] for m in hub.of_type("theme")] == [*themes.names(), None]


async def test_list_and_unknown_change_nothing(tmp_path):
    hub, skill = make(tmp_path)
    assert await skill.run(skill.ctx, ThemeRequest("list")) == LIST
    assert await skill.run(skill.ctx, ThemeRequest("unknown", said="pink")) == f"I don't have a pink theme. {LIST}"
    assert await skill.run(skill.ctx, ThemeRequest("unknown")) == f"I don't have that theme. {LIST}"
    assert hub.of_type("theme") == [] and not (tmp_path / "theme.json").exists()


async def test_a_failed_save_still_changes_the_colours_and_says_so(tmp_path):
    (tmp_path / "theme.json").mkdir()  # os.replace onto a folder fails
    hub, skill = make(tmp_path)
    said = await skill.run(skill.ctx, ThemeRequest("set", "white-rose"))
    assert said == "White and rose theme on, but I couldn't save it, so it won't last past a restart."
    assert hub.of_type("theme")[-1]["name"] == "White and rose"


async def test_a_face_that_connects_gets_the_theme(tmp_path):
    (tmp_path / "theme.json").write_text('{"theme": "blue-purple"}', encoding="utf-8")
    hub, skill = make(tmp_path)
    await hub.handle_message({"type": "face_shown", "face": "hologram"})
    assert hub.of_type("theme") == [themes.message(themes.get("blue-purple"))]


@pytest.mark.parametrize("content", ['{"theme": "pink"}', '{"theme": 3}', "{not json", "[]", '{"theme": null}'])
def test_a_bad_or_empty_saved_file_gives_the_normal_colours(tmp_path, content, caplog):
    (tmp_path / "theme.json").write_text(content, encoding="utf-8")
    assert ThemeSetting(tmp_path / "theme.json").theme is None
    assert ("pink" not in content) or "isn't one ARVEX has" in caplog.text


async def test_claude_can_set_or_clear_the_theme_with_its_tool(tmp_path):
    hub, skill = make(tmp_path)
    tool = skill.tools()[0]
    assert (await tool.run({"theme": "blue-green"}, ToolContext())).text == "Blue and green theme on."
    assert (await tool.run({"theme": "off"}, ToolContext())).text == SAID_OFF
    bad = await tool.run({"theme": "pink"}, ToolContext())
    assert not bad.ok and skill.setting.theme is None


def test_the_selfstate_line_without_a_theme():
    assert "Theme: none (normal colours)." in SelfState().lines()


def final_replies(hub):
    return [m["text"] for m in hub.of_type("transcript") if m["role"] == "assistant" and m["final"]]


@pytest.mark.parametrize(("text", "reply", "kinds"), [
    ("ARVEX, blue and green theme", "Blue and green theme on.", ["theme"]),
    ("switch to the burgundy and gold theme", "Burgundy and gold theme on.", ["theme"]),
    ("use white and rose", "White and rose theme on.", ["theme"]),
    ("switch to the normal theme", SAID_ALREADY_OFF, []),
    ("what themes do you have?", LIST, []),
    ("pink theme", f"I don't have a pink theme. {LIST}", []),
    ("change your theme", LIST, []),
    ("next theme", "Blue and green theme on.", ["theme"]),
    ("change your face", "Changing my face.", ["face"]),
])
async def test_spoken_through_the_assistant(running, tmp_path, text, reply, kinds):  # noqa: F811
    hub, brain = RecordingHub(), FakeBrain()
    skill = ThemeSkill(ThemeSetting(tmp_path / "theme.json"))
    ctx = SkillContext(hub=hub)
    skill.setup(ctx)
    assistant = running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0, skills=[skill], skill_context=ctx))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask(text)
    await wait_for(lambda: hub.states()[-1] == "idle" and len(hub.states()) > 1)
    assert final_replies(hub)[-1] == reply
    assert brain.prompts == []
    assert [m["type"] for m in hub.sent if m["type"] in ("theme", "face")] == kinds
