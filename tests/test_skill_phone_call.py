"""The call skill (#1359): phrases, contact lookup and that no number is ever said or logged. Nothing is dialled."""

import asyncio
import logging
from types import SimpleNamespace

import pytest

from arvex.assistant import Assistant
from arvex.hub import TurnResults, UIHub
from arvex.skills import SkillContext, discover, find_skill, run_skill
from arvex.skills.contacts import ContactsSkill
from arvex.skills.phone_call import (
    EMERGENCY,
    MAX_GOAL_CHARS,
    NOT_SET_UP,
    ONLY_CONTACTS,
    Asked,
    CallRequest,
    PhoneCallSkill,
    parse,
)

from .fakes import FakeMic, FakeSynth, FakeTranscriber
from .test_confirm import FAST_VAD, running, wait_for  # noqa: F401  (running is a fixture)

SAM_LEE, SAM_PATEL, BISTRO, MUM = "+1 555 0100", "+1 555 0101", "+44 20 7946 0000", "+94 77 000 1111"
NUMBERS = (SAM_LEE, SAM_PATEL, BISTRO, MUM)
FILE = f"""
[[contacts]]
name = "Sam Lee"
phone = "{SAM_LEE}"
aliases = ["Sam"]

[[contacts]]
name = "Sam Patel"
phone = "{SAM_PATEL}"
aliases = ["Sam"]

[[contacts]]
name = "The Bistro"
phone = "{BISTRO}"

[[contacts]]
name = "Amma"
phone = "{MUM}"
aliases = ["Mum"]

[[contacts]]
name = "Priya Rao"
email = "priya@example.invalid"
aliases = ["Priya"]
"""


def make(tmp_path, text=FILE):
    path = tmp_path / "contacts.toml"
    if text is not None:
        path.write_text(text, encoding="utf-8")
    skill = PhoneCallSkill(path)
    assert skill.setup(SkillContext())
    return skill


async def say(skill, text):
    request = skill.match(text)
    assert request is not None, text
    return await skill.run(SkillContext(), request)


@pytest.mark.parametrize("text,who,goal", [
    ("call Mum", "Mum", ""),
    ("Call Mum.", "Mum", ""),
    ("ring the Bistro to book a table for three at 7pm", "the Bistro", "to book a table for three at 7pm"),
    ("phone Sam about Friday", "Sam", "about Friday"),
    ("Hey ARVEX, please call the Bistro and book a table", "the Bistro", "to book a table"),
    ("ARVEX, can you ring Sam Lee?", "Sam Lee", ""),
    ("call up Priya to say I'm late please", "Priya", "to say I'm late"),
    ("call Mum back", "Mum", ""),
    ("ring Amma on FaceTime", "Amma", ""),
    ("call Sam back about Friday", "Sam", "about Friday"),
    ("call the Bistro again to book a table now", "the Bistro", "to book a table"),
])
def test_call_phrases_give_the_name_and_goal(text, who, goal):
    assert parse(text) == Asked(who, goal)


@pytest.mark.parametrize("text", [
    "call me Tony", "what do you call this", "call it a day", "remind me to call the bank", "cancel the call",
    "call", "ring", "phone number", "phone pairing code", "call me back", "who should I call",
    "call a b c d e f g", "please call off the meeting", "recall Sam",
    "Phone Link isn't working", "phone battery low", "phone screen is cracked", "phone settings",
    "call Mum tomorrow", "ring Sam later", "ring Sam at 5", "call Priya in ten minutes", "call Mum on Friday",
    "call the Bistro tonight to book a table", "phone Sam next week",
])
def test_other_sentences_are_left_to_the_usual_handlers(tmp_path, text):
    assert make(tmp_path).match(text) is None


async def test_one_match_says_the_name_and_goal(tmp_path):
    skill = make(tmp_path)
    said = await say(skill, "ring the Bistro to book a table for three at 7pm")
    assert said == f"The Bistro, to book a table for three at 7pm. {NOT_SET_UP}"
    assert skill.last_request == CallRequest("The Bistro", "to book a table for three at 7pm")


async def test_one_match_with_no_goal_says_just_the_name(tmp_path):
    assert await say(make(tmp_path), "call Mum") == f"Amma. {NOT_SET_UP}"
    assert await say(make(tmp_path), "phone Sam Lee") == f"Sam Lee. {NOT_SET_UP}"
    assert await say(make(tmp_path), "call my mum") == f"Amma. {NOT_SET_UP}"
    assert await say(make(tmp_path), "call Mum back") == f"Amma. {NOT_SET_UP}"
    assert await say(make(tmp_path), "call Mum on FaceTime") == f"Amma. {NOT_SET_UP}"


def test_a_long_goal_is_cut_at_a_space():
    goal = parse("call Sam to " + "say hello " * 40).goal
    assert len(goal) <= len("to ") + MAX_GOAL_CHARS
    assert goal.split()[-1] in ("say", "hello")


async def test_an_emergency_number_is_never_looked_up(tmp_path):
    skill = make(tmp_path)
    for number in ("999", "911", "112"):
        assert await say(skill, f"call {number}") == EMERGENCY.format(n=number)
        assert skill.last_request is None


async def test_unknown_name_says_so_and_nothing_else(tmp_path):
    skill = make(tmp_path, '[[contacts]]\nname = "Amma"\nphone = "1"\n')
    assert await say(skill, "call the Bistro to book a table") == "I don't have a Bistro in your contacts."
    assert skill.last_request is None


async def test_no_contacts_file_never_guesses(tmp_path):
    skill = make(tmp_path, None)
    assert await say(skill, "call Mum") == "I don't have a Mum in your contacts."
    assert skill.last_request is None


async def test_two_matches_asks_which(tmp_path):
    skill = make(tmp_path)
    assert await say(skill, "call Sam") == "Which Sam do you mean, Sam Lee or Sam Patel?"
    assert skill.last_request is None


async def test_contact_without_a_number_says_so(tmp_path):
    assert await say(make(tmp_path), "call Priya") == "I don't have a number for Priya Rao."


async def test_a_failed_lookup_clears_the_last_request(tmp_path):
    skill = make(tmp_path)
    await say(skill, "call Mum")
    assert skill.last_request == CallRequest("Amma")
    await say(skill, "call Sam")
    assert skill.last_request is None


async def test_an_edited_file_is_used_after_reload_my_contacts(tmp_path):
    path = tmp_path / "contacts.toml"
    path.write_text('[[contacts]]\nname = "Amma"\nphone = "1"\n', encoding="utf-8")
    contacts, calls = ContactsSkill(path), PhoneCallSkill(path)
    skills = [contacts, calls]
    for skill in skills:
        skill.setup(SkillContext())
    assert await say(calls, "call the Bistro") == "I don't have a Bistro in your contacts."
    path.write_text(FILE, encoding="utf-8")
    skill, request = find_skill(skills, "reload my contacts")
    assert skill is contacts
    assert [p async for p in run_skill(skill, SkillContext(), request)] == ["Reloaded. I have 5 contacts."]
    skill, request = find_skill(skills, "call the Bistro")
    assert skill is calls
    assert [p async for p in run_skill(skill, SkillContext(), request)] == [f"The Bistro. {NOT_SET_UP}"]


async def test_a_broken_file_asks_instead_of_failing(tmp_path):
    skill = make(tmp_path, '[[contacts]]\nname = "Amma"\nphone = "1\n')
    assert await say(skill, "call Amma") == "I don't have a Amma in your contacts."


async def test_the_number_is_never_spoken_or_logged(tmp_path, caplog):
    skill = make(tmp_path)
    spoken = []
    with caplog.at_level(logging.DEBUG):
        for text in ("call Mum", "ring the Bistro to book a table", "phone Sam", "call Sam Patel about Friday",
                     "call Priya", "call Bob"):
            spoken.append(await say(skill, text))
    shown = " ".join(spoken) + caplog.text + repr(skill.last_request)
    for number in NUMBERS:
        assert number not in shown
        assert number.replace(" ", "") not in shown.replace(" ", "")


async def test_a_number_said_out_loud_is_not_dialled(tmp_path):
    skill = make(tmp_path)
    for text in (f"call {SAM_LEE}", "ring 07700 900123 to book a table"):
        assert await say(skill, text) == ONLY_CONTACTS
        assert skill.last_request is None


async def test_a_name_with_a_few_digits_is_still_looked_up(tmp_path):
    skill = make(tmp_path, '[[contacts]]\nname = "Studio 54"\nphone = "1"\n')
    assert await say(skill, "call Studio 54") == f"Studio 54. {NOT_SET_UP}"


def test_a_siri_shortcut_call_is_left_to_the_phone_tool(tmp_path):
    turns = TurnResults()
    turns._open["t1"] = (None, [])  # an open /api/ask turn, as the phone server makes one
    assistant = SimpleNamespace(current_turn="t1")
    skill = PhoneCallSkill(tmp_path / "c.toml")
    skill.setup(SkillContext(hub=SimpleNamespace(turns=turns), assistant=assistant))
    assert skill.match("call Mum") is None
    assistant.current_turn = ""  # the PC mic
    assert skill.match("call Mum") == Asked("Mum")


class AskedBrain:
    """Claude's stand-in: records what reached it."""

    def __init__(self):
        self.prompts = []

    def reset(self):
        pass

    async def reply(self, text, **_kw):
        self.prompts.append(text)
        yield "Ringing her on your iPhone. "


async def test_a_shortcut_call_reaches_claude_through_the_real_wiring(running, tmp_path):  # noqa: F811
    """Built as main.py does it (setup first, then the Assistant), so a renamed hub or turn attribute fails here."""
    path = tmp_path / "contacts.toml"
    path.write_text(FILE, encoding="utf-8")
    hub, brain = UIHub(), AskedBrain()
    ctx = SkillContext(hub=hub)
    skill = PhoneCallSkill(path)
    assert skill.setup(ctx)
    running(Assistant(hub, brain, FakeSynth(), FakeTranscriber([]), FakeMic(), segmenter_config=FAST_VAD,
                      follow_up_seconds=0, skills=[skill], skill_context=ctx))
    await wait_for(lambda: hub.state == "idle")
    turn, future = hub.turns.open()  # what POST /api/ask does for the Siri Shortcut
    await hub.handle_message({"type": "ask", "text": "call Mum", "remote": True, "turn": turn, "brief": True})
    await asyncio.wait_for(future, 3)
    assert brain.prompts == ["call Mum"] and skill.last_request is None
    await wait_for(lambda: hub.state == "idle")
    await hub.handle_message({"type": "ask", "text": "call Mum"})  # typed at the PC: this skill answers
    await wait_for(lambda: skill.last_request == CallRequest("Amma"))
    assert brain.prompts == ["call Mum"]


def test_found_with_the_other_skills_and_has_no_tools():
    assert PhoneCallSkill in discover()
    assert PhoneCallSkill().tools() == []
