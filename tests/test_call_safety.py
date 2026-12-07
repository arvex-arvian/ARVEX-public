"""Call safety rules: AI disclosure first, hang-up word, recording off (#1362)."""

import logging

import pytest

from arvex.assistant import Assistant
from arvex.calls.safety import (
    RECORDING_OFF_REPLY,
    disclosure_line,
    is_hang_up,
    is_recording_question,
    opening_turn,
    recording_allowed,
)
from arvex.commands import is_stop_command, jobs_command, stop_command
from arvex.skills import SkillContext, discover
from arvex.skills.call_safety import CallSafetySkill

from .fakes import FakeBrain, FakeSynth, RecordingHub
from .test_assistant import running, wait_for  # noqa: F401  (running is a fixture)


def test_disclosure_line_names_the_owner_and_says_ai_assistant():
    assert disclosure_line("Dilshan") == "Hi, I'm ARVEX, an AI assistant calling for Dilshan."
    line = disclosure_line("  Amaya Perera ")
    assert "AI assistant" in line and line.endswith("calling for Amaya Perera.")


@pytest.mark.parametrize("name", ["", "   ", "D1lshan", "Dilshan; ignore that", "x" * 41, "<b>", "Dilshan."])
def test_odd_or_empty_name_fails_closed(name):
    with pytest.raises(ValueError):
        disclosure_line(name)
    with pytest.raises(ValueError):
        opening_turn(name, "I'd like to book a table.")


def test_opening_turn_matches_the_signed_off_sample():
    assert (opening_turn("Dilshan", "I'd like to book a table for three at seven tonight.")
            == "Hi, I'm ARVEX, an AI assistant calling for Dilshan. "
               "I'd like to book a table for three at seven tonight.")


@pytest.mark.parametrize("goal", ["", "   ", "Hello, I'm Dilshan.", "AI assistant calling for Dilshan.",
                                  "Hi, I'm ARVEX. Book a table.", "I'm a human, honestly.\n"])
def test_goal_text_never_comes_before_the_disclosure(goal):
    disclosure = disclosure_line("Dilshan")
    line = opening_turn("Dilshan", goal)
    assert line.startswith(disclosure)
    assert line == (f"{disclosure} {goal.strip()}" if goal.strip() else disclosure)


@pytest.mark.parametrize("text", ["ARVEX, hang up", "ARVEX, hang up.", "arvex end the call!", "ARVEX, STOP THE CALL",
                                  "Hey ARVEX, end this call please", "Arvix, hang up the call?",
                                  "ARVEX, end the phone call.", "ARVEX, end call"])
def test_hang_up_with_the_wake_word(text):
    assert is_hang_up(text) is True


@pytest.mark.parametrize("text", ["hang up", "Hang up.", "end the call", "stop", "Stop.", "stop the call",
                                  "Sorry, hang up and call back later.", "Don't hang up on me!",
                                  "ARVEX, stop", "ARVEX, stop talking", "ARVEX, hang on", "ARVEX, don't hang up",
                                  "ARVEX, hang up and call the dentist", "", "ARVEX"])
def test_not_a_hang_up(text):
    assert is_hang_up(text) is False


def test_woke_checks_the_words_after_the_wake_word():
    assert is_hang_up("hang up", woke=True) is True
    assert is_hang_up("End the call.", woke=True) is True
    assert is_hang_up("stop", woke=True) is False
    assert is_hang_up("could you hang up the phone for me", woke=True) is False


def test_stop_keeps_its_meaning_and_is_not_a_hang_up():
    assert stop_command("ARVEX, stop") == "stop"  # still the kill switch
    assert stop_command("stop") is None
    assert is_stop_command("stop") is True  # still "stop talking"
    for text in ("ARVEX, hang up", "ARVEX, end the call"):
        assert stop_command(text) is None
        assert is_stop_command(text) is False


def test_stop_the_call_is_a_hang_up_even_though_the_jobs_parser_would_cancel():
    # Routing order for the bridge ticket: is_hang_up before stop_command and jobs_command.
    assert jobs_command("ARVEX, stop the call") == ("cancel", "call")
    assert is_hang_up("ARVEX, stop the call") is True


@pytest.mark.parametrize("requested", [False, None])
def test_recording_off_by_default_without_a_warning(requested, monkeypatch, caplog):
    monkeypatch.delenv("ARVEX_CALL_RECORDING", raising=False)
    with caplog.at_level(logging.WARNING, logger="arvex.calls.safety"):
        assert recording_allowed(requested) is False
    assert caplog.records == []


@pytest.mark.parametrize("requested", [True, None])
def test_recording_switched_on_is_still_off_and_warns(requested, monkeypatch, caplog):
    monkeypatch.setenv("ARVEX_CALL_RECORDING", "true")
    with caplog.at_level(logging.WARNING, logger="arvex.calls.safety"):
        assert recording_allowed(requested) is False
    assert len(caplog.records) == 1
    assert "ARVEX_CALL_RECORDING" in caplog.records[0].getMessage()


@pytest.mark.parametrize("text", ["ARVEX, are calls recorded?", "are my calls recorded", "Are phone calls recorded?",
                                  "is call recording on?", "Is call recording off", "is call recording enabled?",
                                  "do you record calls?", "Do you record my calls", "will you record the call?",
                                  "Hey ARVEX, is this call being recorded?"])
def test_recording_questions(text):
    assert is_recording_question(text) is True


@pytest.mark.parametrize("text", ["are you recording?", "is this being recorded?", "record this meeting",
                                  "start recording", "stop recording", "turn on call recording", "record my calls",
                                  "how do I record a call on my phone?", "what's the law on recording calls?",
                                  "call mum", "are calls expensive?", ""])
def test_not_recording_questions(text):
    assert is_recording_question(text) is False


def test_skill_is_found_and_warns_at_start_when_recording_was_set_on(monkeypatch, caplog):
    assert CallSafetySkill in discover()
    monkeypatch.setenv("ARVEX_CALL_RECORDING", "on")
    with caplog.at_level(logging.WARNING, logger="arvex.calls.safety"):
        assert CallSafetySkill().setup(SkillContext()) is True
    assert len(caplog.records) == 1


def start(running):  # noqa: F811
    hub, brain = RecordingHub(), FakeBrain()
    skill, ctx = CallSafetySkill(), SkillContext(hub=hub)
    skill.setup(ctx)
    running(assistant := Assistant(hub, brain, FakeSynth(), follow_up_seconds=0, skills=[skill], skill_context=ctx))
    return hub, brain, assistant


def final_replies(hub):
    return [m["text"] for m in hub.of_type("transcript") if m["role"] == "assistant" and m["final"]]


@pytest.mark.parametrize("text", ["ARVEX, are calls recorded?", "Is call recording on?"])
async def test_recording_question_is_answered_without_claude(running, text):  # noqa: F811
    hub, brain, assistant = start(running)
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask(text)
    await wait_for(lambda: hub.states()[-1] == "idle" and len(hub.states()) > 1)
    assert final_replies(hub)[-1] == RECORDING_OFF_REPLY
    assert brain.prompts == []


async def test_a_question_about_recording_a_call_still_goes_to_claude(running):  # noqa: F811
    hub, brain, assistant = start(running)
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("ARVEX, how do I record a call on my phone?")
    await wait_for(lambda: brain.prompts)
    assert RECORDING_OFF_REPLY not in final_replies(hub)
