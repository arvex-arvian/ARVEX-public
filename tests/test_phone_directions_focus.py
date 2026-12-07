"""'Navigate home', 'turn on Do Not Disturb' and 'open Spotify' through the Siri Shortcut (#122).

The allow-list for the two new kinds, the tool Claude sees, and what is logged. Played against the real /api/ask
with a fake brain (test_phone_ask.py). No phone, microphone or API key.
"""
# ruff: noqa: F811  (every test takes the imported `office` fixture by name)

import logging

import pytest

from arvex.phone_actions import NEEDS_YES, clean_action
from arvex.skills import SkillContext
from arvex.skills.phone_tasks import ONLY_SHORTCUT, PROPOSED, PhoneActionTool

from .test_confirm import running  # noqa: F401  (a fixture)
from .test_phone_ask import ask, office  # noqa: F401  (office is a fixture)

# --- the allow-list ----------------------------------------------------------------------------


def test_directions_keep_the_place_as_said_capped_and_one_plain_line():
    assert clean_action({"kind": "directions", "to": "home"}) == {"kind": "directions", "to": "home"}
    action = clean_action({"kind": "directions", "to": "the\n\x00office‮ " + "x" * 200})
    assert action["to"].startswith("the office") and len(action["to"]) == 80
    assert not any(ch in action["to"] for ch in "\n\x00‮")
    for to in [None, "", "  \n ", 5]:
        assert clean_action({"kind": "directions", "to": to}) is None, to


@pytest.mark.parametrize(("mode", "kept"), [
    ("driving", "driving"), (" Walking ", "walking"), ("TRANSIT", "transit"),
    ("cycling", None), ("fly", None), ("driving; rm -rf /", None), ("d" * 400, None), (7, None), (None, None),
])
def test_a_bad_or_missing_mode_is_dropped_and_the_directions_are_kept(mode, kept):
    action = clean_action({"kind": "directions", "to": "home", "mode": mode})
    assert action == ({"kind": "directions", "to": "home", "mode": kept} if kept else
                      {"kind": "directions", "to": "home"})


@pytest.mark.parametrize(("state", "kept"), [("on", "on"), ("OFF", "off"), (" On\n", "on")])
def test_focus_takes_on_or_off(state, kept):
    assert clean_action({"kind": "focus", "state": state}) == {"kind": "focus", "state": kept}


@pytest.mark.parametrize("state", ["onward", "on and open Mail", "of", "toggle", "sleep", "", None, 1, True])
def test_any_other_focus_state_means_no_action(state):
    assert clean_action({"kind": "focus", "state": state}) is None


def test_unknown_fields_such_as_a_url_or_shell_text_are_dropped():
    assert clean_action({"kind": "directions", "to": "home", "url": "https://evil.example", "cmd": "rm -rf /",
                         "state": "on", "via": "facetime"}) == {"kind": "directions", "to": "home"}
    assert clean_action({"kind": "focus", "state": "on", "to": "home", "mode": "Work",
                         "shortcut": "Delete All"}) == {"kind": "focus", "state": "on"}
    assert "mode" not in clean_action({"kind": "call", "to": "Sam", "mode": "walking"})


def test_open_spotify_is_still_an_open_app():
    assert clean_action({"kind": "open_app", "app": "Spotify"}) == {"kind": "open_app", "app": "Spotify"}


def test_neither_new_kind_waits_for_a_yes():
    assert "directions" not in NEEDS_YES and "focus" not in NEEDS_YES


# --- the tool Claude sees -----------------------------------------------------------------------

def test_the_tool_lists_both_kinds_and_their_fields():
    tool = PhoneActionTool(SkillContext())
    props = tool.input_schema["properties"]
    assert {"directions", "focus", "open_app"} <= set(props["kind"]["enum"])
    assert props["mode"]["enum"] == ["driving", "walking", "transit"]
    assert props["state"]["enum"] == ["on", "off"]
    assert "directions" in props["to"]["description"]
    for words in ["directions (to, mode", "navigate", "take me to", "focus (state", "Do Not Disturb"]:
        assert words in tool.description, words
    assert ".A" not in tool.description  # the joined lines keep their spaces


# --- through /api/ask ---------------------------------------------------------------------------

@pytest.mark.parametrize("action", [
    {"kind": "directions", "to": "home"},
    {"kind": "directions", "to": "the office", "mode": "transit"},
    {"kind": "focus", "state": "on"},
    {"kind": "focus", "state": "off"},
])
async def test_directions_and_focus_come_back_at_once(office, action):
    office.brain.script["do it"] = ("Done.", [action])
    response, body = await ask(office, "do it")
    assert (response.status, body) == (200, {"reply": "Done.", "actions": [action]})
    assert office.brain.results == [PROPOSED]


async def test_a_bad_focus_state_sends_nothing_to_the_phone(office):
    office.brain.script["go"] = ("Ok.", [{"kind": "focus", "state": "sleep"}])
    _, body = await ask(office, "go")
    assert body["actions"] == []
    assert office.brain.results == ["I can't do that on the phone."]


async def test_the_log_names_the_kind_never_the_place(office, caplog):
    office.brain.script["go"] = ("Ok.", [{"kind": "directions", "to": "Secret Street 9", "mode": "walking"}])
    with caplog.at_level(logging.DEBUG):
        _, body = await ask(office, "go")
    assert body["actions"][0]["to"] == "Secret Street 9"
    assert "Phone action proposed: directions" in caplog.text
    assert "Secret Street" not in caplog.text


@pytest.mark.parametrize("args", [{"kind": "directions", "to": "home"}, {"kind": "focus", "state": "on"}])
async def test_outside_a_shortcut_turn_they_are_refused(args):
    hub = type("Hub", (), {"turns": type("T", (), {"is_open": staticmethod(lambda turn: False)})()})()
    result = await PhoneActionTool(SkillContext(hub=hub)).run(args, None)
    assert result.text == ONLY_SHORTCUT and not result.ok
