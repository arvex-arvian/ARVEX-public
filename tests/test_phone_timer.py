"""'Hey Siri, ARVEX, set a timer for 10 minutes' through the Siri Shortcut (#17).

The allow-list for the timer kind, the tool Claude sees and what it says back. Played against the real /api/ask
with a fake brain (test_phone_ask.py). No phone, microphone or API key.
"""
# ruff: noqa: F811  (every test takes the imported `office` fixture by name)

import logging

import pytest

from arvex.phone_actions import NEEDS_YES, TIMER_MAX_SECONDS, clean_action, spoken_duration, timer_seconds
from arvex.skills import SkillContext
from arvex.skills.phone_tasks import ONLY_SHORTCUT, TIMER_BAD_LENGTH, PhoneActionTool, timer_set

from .test_confirm import running  # noqa: F401  (a fixture)
from .test_phone_ask import ask, office  # noqa: F401  (office is a fixture)

# --- the allow-list ----------------------------------------------------------------------------


@pytest.mark.parametrize(("said", "seconds"), [
    ("480", 480), ("8 minutes", 480), ("10 minutes", 600), ("1 hour", 3600), ("an hour", 3600),
    ("a minute", 60), ("90 seconds", 90), ("1 hour 30 minutes", 5400), ("1 hour and 30 minutes", 5400),
    ("2 hours, 5 minutes and 10 seconds", 7510), (" 10 MINS ", 600), ("10min", 600), ("1.5 hours", 5400),
    ("1 second", 1), ("24 hours", TIMER_MAX_SECONDS), ("86400", TIMER_MAX_SECONDS),
])
def test_a_good_duration_is_sent_as_whole_seconds_in_digits(said, seconds):
    assert timer_seconds(said) == seconds
    assert clean_action({"kind": "timer", "duration": said}) == {"kind": "timer", "duration": str(seconds)}


@pytest.mark.parametrize("said", [
    "0", "0 minutes", "0.2 seconds", "-5 minutes", "-300", "25 hours", "86401", "24 hours 1 second",
    "ten minutes", "half an hour", "10 minutes please", "5 minutes; rm -rf /", "10 parsecs",
    "1 hour 1 hour", "1 hour 30", "minutes", "", "   ", "١٠ minutes", "1" * 41, "1 minute and " + "1" * 30,
    None, 480, 8.5, True, ["8 minutes"],
])
def test_zero_negative_over_a_day_or_junk_means_no_action(said):
    assert clean_action({"kind": "timer", "duration": said}) is None


def test_cleaning_twice_keeps_the_same_seconds():
    once = clean_action({"kind": "timer", "duration": "1 hour 30 minutes", "label": "pasta"})
    assert clean_action(once) == once == {"kind": "timer", "duration": "5400", "label": "pasta"}


def test_a_label_is_optional_plain_and_capped():
    assert clean_action({"kind": "timer", "duration": "8 minutes", "label": "pasta\n\x00‮"}) == {
        "kind": "timer", "duration": "480", "label": "pasta"}
    for label in [None, 5, "x" * 41]:
        assert clean_action({"kind": "timer", "duration": "8 minutes", "label": label}) == {
            "kind": "timer", "duration": "480"}, label


def test_a_smuggled_field_is_dropped():
    assert clean_action({"kind": "timer", "duration": "8 minutes", "url": "https://evil.example",
                         "cmd": "rm -rf /", "to": "Mum", "text": "hi", "when": "7"}) == {
        "kind": "timer", "duration": "480"}
    assert clean_action({"kind": "stopwatch", "duration": "8 minutes"}) is None


def test_a_timer_needs_no_yes():
    assert "timer" not in NEEDS_YES


@pytest.mark.parametrize(("seconds", "said"), [
    (480, "8 minutes"), (60, "1 minute"), (3600, "1 hour"), (5400, "1 hour 30 minutes"), (65, "1 minute 5 seconds"),
    (1, "1 second"), (TIMER_MAX_SECONDS, "24 hours"), (3661, "1 hour 1 minute 1 second"),
])
def test_the_length_is_said_back_plainly(seconds, said):
    assert spoken_duration(seconds) == said
    assert timer_set(str(seconds)) == f"Timer set. {said}."


# --- the tool Claude sees -----------------------------------------------------------------------

def test_the_tool_offers_a_timer_with_a_duration_and_a_label():
    tool = PhoneActionTool(SkillContext())
    props = tool.input_schema["properties"]
    assert "timer" in props["kind"]["enum"]
    assert props["duration"]["type"] == "string" and "8 minutes" in props["duration"]["description"]
    assert props["label"]["type"] == "string"
    assert "timer (duration" in tool.description and "not set_timer" in tool.description
    assert ".A" not in tool.description


# --- through /api/ask ---------------------------------------------------------------------------

@pytest.mark.parametrize(("duration", "label", "seconds", "line"), [
    ("8 minutes", "pasta", "480", "Timer set. 8 minutes."),
    ("10 minutes", None, "600", "Timer set. 10 minutes."),
    ("1 hour", None, "3600", "Timer set. 1 hour."),
])
async def test_a_timer_comes_back_at_once_with_its_seconds(office, duration, label, seconds, line):
    raw = {"kind": "timer", "duration": duration, **({"label": label} if label else {})}
    office.brain.script["set a timer"] = ("Timer set.", [raw])
    response, body = await ask(office, "set a timer")
    sent = {"kind": "timer", "duration": seconds, **({"label": label} if label else {})}
    assert (response.status, body) == (200, {"reply": "Timer set.", "actions": [sent]})
    assert office.brain.results == [line]  # no yes needed


@pytest.mark.parametrize("duration", ["0 minutes", "-5 minutes", "25 hours", "a while", None])
async def test_a_bad_length_sends_nothing_and_says_so(office, duration):
    office.brain.script["set a timer"] = ("Ok.", [{"kind": "timer", "duration": duration}])
    _, body = await ask(office, "set a timer")
    assert body["actions"] == []
    assert office.brain.results == [TIMER_BAD_LENGTH] == ["I couldn't catch how long."]


async def test_the_log_names_the_kind_never_the_label(office, caplog):
    office.brain.script["go"] = ("Ok.", [{"kind": "timer", "duration": "8 minutes", "label": "Secret pasta"}])
    with caplog.at_level(logging.DEBUG):
        _, body = await ask(office, "go")
    assert body["actions"][0]["label"] == "Secret pasta"
    assert "Phone action proposed: timer" in caplog.text
    assert "Secret pasta" not in caplog.text


async def test_outside_a_shortcut_turn_it_is_refused():
    hub = type("Hub", (), {"turns": type("T", (), {"is_open": staticmethod(lambda turn: False)})()})()
    result = await PhoneActionTool(SkillContext(hub=hub)).run({"kind": "timer", "duration": "8 minutes"}, None)
    assert result.text == ONLY_SHORTCUT and not result.ok
