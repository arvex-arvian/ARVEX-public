"""The face's TV layout, readable from the sofa, switched by voice for the session (#83)."""

from types import SimpleNamespace

import pytest

from arvex.assistant import Assistant
from arvex.brain import SYSTEM_PROMPT
from arvex.config import Settings
from arvex.selfstate import SelfState
from arvex.skills import SkillContext, discover
from arvex.skills.face_layout import SAID_BAD_CHOICE, FaceLayoutSkill, layout_command
from arvex.tools import ToolContext
from arvex.tools.base import Tier

from .fakes import FakeBrain, FakeSynth, RecordingHub
from .test_assistant import running, wait_for  # noqa: F401  (running is a fixture)

# --- the setting -----------------------------------------------------------------------------------

def test_the_layout_setting_defaults_to_desk(monkeypatch, tmp_path):
    monkeypatch.delenv("ARVEX_FACE_LAYOUT", raising=False)
    assert Settings.from_env(tmp_path / "missing.env").face_layout == "desk"


def test_the_layout_setting_takes_tv_in_any_case(monkeypatch, tmp_path):
    monkeypatch.setenv("ARVEX_FACE_LAYOUT", "TV")
    assert Settings.from_env(tmp_path / "missing.env").face_layout == "tv"


@pytest.mark.parametrize("value", ["big", "sofa", "desk tv"])
def test_a_bad_layout_stops_arvex_starting_and_says_what_is_allowed(monkeypatch, tmp_path, value):
    monkeypatch.setenv("ARVEX_FACE_LAYOUT", value)
    with pytest.raises(ValueError) as caught:
        Settings.from_env(tmp_path / "missing.env")
    assert str(caught.value) == f"ARVEX_FACE_LAYOUT must be one of desk, tv, got {value!r}"


def test_the_layout_setting_is_documented():
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    assert "\nARVEX_FACE_LAYOUT=" in (root / ".env.example").read_text(encoding="utf-8")
    assert "`ARVEX_FACE_LAYOUT`" in (root / "docs" / "CONFIGURATION.md").read_text(encoding="utf-8")
    assert "TV layout" in (root / "docs" / "design" / "FACE.md").read_text(encoding="utf-8")
    assert "TV mode" in (root / "docs" / "VOICE_COMMANDS.md").read_text(encoding="utf-8")


# --- the spoken phrases ----------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["switch to TV layout", "TV mode", "TV layout", "big screen mode",
                                  "ARVEX, TV mode.", "switch to T.V. mode please", "turn on TV mode",
                                  "go to the big screen layout", "TV mode on"])
def test_tv_phrases(text):
    assert layout_command(text) == "tv"


@pytest.mark.parametrize("text", ["desk layout", "normal layout", "desk mode", "switch back to desk layout",
                                  "Go back to the normal layout.", "can you switch to desk mode"])
def test_desk_phrases(text):
    assert layout_command(text) == "desk"


@pytest.mark.parametrize("text", ["switch layout", "change the layout", "toggle layout"])
def test_toggle_phrases(text):
    assert layout_command(text) == "toggle"


@pytest.mark.parametrize("text", ["what is TV mode?", "is the layout on TV?", "turn on the TV", "normal mode",
                                  "switch to the desk", "put the TV on", "what's on TV tonight", "", "layout",
                                  "switch to TV layout and tell me a joke about televisions"])
def test_not_layout_commands(text):
    assert layout_command(text) is None


# --- the skill and its tool ------------------------------------------------------------------------

def make(layout="desk", state=None):
    hub = RecordingHub()
    skill = FaceLayoutSkill()
    ctx = SkillContext(settings=SimpleNamespace(face_layout=layout), hub=hub,
                       assistant=SimpleNamespace(self_state=state) if state is not None else None)
    assert skill.setup(ctx)
    return hub, skill


def test_found_with_the_other_skills_with_one_safe_tool():
    assert FaceLayoutSkill in discover()
    _, skill = make()
    tools = skill.tools()
    assert [t.name for t in tools] == ["set_layout"]
    assert tools[0].tier_for({"layout": "tv"}) is Tier.SAFE and tools[0].untrusted is False
    assert tools[0].input_schema["properties"]["layout"]["enum"] == ["desk", "tv", "toggle"]
    assert skill.tier_for("tv") is Tier.SAFE


async def test_a_new_face_is_told_the_setting_not_marked_as_switched():
    hub, skill = make("tv")
    await hub.handle_message({"type": "face_shown", "face": "contour"})
    assert hub.of_type("layout") == [{"type": "layout", "layout": "tv", "switched": False}]


async def test_the_tool_switches_and_says_one_short_line():
    hub, skill = make()
    tool = skill.tools()[0]
    assert (await tool.run({"layout": "tv"}, ToolContext())).text == "TV layout on."
    assert hub.of_type("layout")[-1] == {"type": "layout", "layout": "tv", "switched": True}
    assert (await tool.run({"layout": "tv"}, ToolContext())).text == "Already in TV layout."
    assert len(hub.of_type("layout")) == 2  # sent again, so every open face agrees
    assert (await tool.run({"layout": "toggle"}, ToolContext())).text == "Desk layout on."
    assert (await tool.run({"layout": "desk"}, ToolContext())).text == "Already in desk layout."
    assert skill.layout == "desk"


@pytest.mark.parametrize("args", [{"layout": "big"}, {}, {"layout": None}, {"layout": ["tv"]}])
async def test_the_tool_refuses_anything_but_desk_tv_or_toggle(args):
    hub, skill = make()
    result = await skill.tools()[0].run(args, ToolContext())
    assert not result.ok and result.text == SAID_BAD_CHOICE
    assert skill.layout == "desk" and hub.of_type("layout") == []


async def test_a_cancelled_tool_call_changes_nothing():
    hub, skill = make()
    ctx = ToolContext()
    ctx.cancelled.set()
    result = await skill.tools()[0].run({"layout": "tv"}, ctx)
    assert not result.ok and skill.layout == "desk" and hub.of_type("layout") == []


async def test_d_on_the_face_switches_for_the_session_and_the_other_faces_follow():
    state = SelfState()
    hub, skill = make(state=state)
    await hub.handle_message({"type": "layout", "layout": "tv"})  # D on the face
    assert skill.layout == "tv" and state.layout == "tv"
    assert hub.of_type("layout")[-1] == {"type": "layout", "layout": "tv", "switched": True}
    hub.sent.clear()
    await hub.handle_message({"type": "face_shown", "face": "contour"})  # a face connecting later gets it too
    assert hub.of_type("layout") == [{"type": "layout", "layout": "tv", "switched": True}]


@pytest.mark.parametrize("value", ["big", None, 1, ["tv"], {"tv": 1}])
async def test_a_bad_layout_from_a_face_is_ignored(value):
    hub, skill = make()
    await hub.handle_message({"type": "layout", "layout": value})
    assert skill.layout == "desk" and hub.of_type("layout") == []


def test_a_restart_goes_back_to_the_setting():
    _, skill = make("tv")
    assert skill.layout == "tv" and skill.switched is False


# --- self-state and the brain ----------------------------------------------------------------------

def test_self_state_names_the_layout_and_how_to_change_it():
    assert not any(line.startswith("Layout:") for line in SelfState().lines())  # no skill, no line
    assert "Layout: desk, the default. Say \"TV layout\" for the sofa." in SelfState(layout="desk").lines()
    assert ("Layout: TV, for this session. The default is desk. Say \"desk layout\" or \"TV layout\"."
            in SelfState(layout="tv").lines())
    assert any(line.startswith("Layout: TV, the default.")
               for line in SelfState(layout="tv", default_layout="tv").lines())


def test_the_self_state_follows_the_setting_from_the_first_turn():
    state = SelfState()
    _, skill = make("tv", state)
    assert state.layout == "tv" and state.default_layout == "tv"


def test_claude_is_told_about_the_layout_tool():
    assert "set_layout" in SYSTEM_PROMPT


# --- by voice, end to end --------------------------------------------------------------------------

def final_replies(hub):
    return [m["text"] for m in hub.of_type("transcript") if m["role"] == "assistant" and m["final"]]


@pytest.mark.parametrize("text, layout, said", [("TV mode", "tv", "TV layout on."),
                                                ("Switch to TV layout", "tv", "TV layout on."),
                                                ("big screen mode", "tv", "TV layout on."),
                                                ("switch layout", "tv", "TV layout on."),
                                                ("desk layout", "desk", "Already in desk layout.")])
async def test_said_aloud_it_switches_without_claude(running, text, layout, said):  # noqa: F811
    hub, brain, state = RecordingHub(), FakeBrain(), SelfState()
    skill = FaceLayoutSkill()
    ctx = SkillContext(settings=SimpleNamespace(face_layout="desk"), hub=hub)
    skill.setup(ctx)
    assistant = running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0, self_state=state,
                                  skills=[skill], skill_context=ctx))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask(text)
    await wait_for(lambda: hub.states()[-1] == "idle" and len(hub.states()) > 1)
    assert brain.prompts == []  # no other command took it, and Claude wasn't asked
    assert hub.of_type("layout")[-1] == {"type": "layout", "layout": layout, "switched": True}
    assert final_replies(hub)[-1] == said
    assert state.layout == layout
