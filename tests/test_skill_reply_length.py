"""Set how much ARVEX says by voice, kept across restarts (#795)."""

import asyncio

import pytest

from arvex import reply_length
from arvex.brain import (
    BRIEF_NOTE,
    OFFICE_LESSONS_PROMPT,
    OWNER_RULES_PROMPT,
    REPLY_LENGTH_LINES,
    SYSTEM_PROMPT,
    WEB_SEARCH_OFF,
    Brain,
)
from arvex.reply_length import BRIEF, MORE, NORMAL, ReplyLength
from arvex.skills import SkillContext, discover, find_skill, load_skills
from arvex.skills.reply_length import ReplyLengthSkill, reply_length_command

from .fakes import FakeClient, FakeStream

SET_PHRASES = [
    ("keep your answers short", BRIEF), ("be brief", BRIEF), ("shorter answers", BRIEF),
    ("ARVEX, be brief.", BRIEF), ("keep your replies short", BRIEF), ("short answers please", BRIEF),
    ("be brief from now on", BRIEF), ("Hey ARVEX, please keep your answers short from now on", BRIEF),
    ("you can say more", MORE), ("longer answers", MORE), ("give me more detail from now on", MORE),
    ("more detailed answers", MORE), ("you can talk more", MORE), ("Longer answers, please.", MORE),
    ("talk normally", NORMAL), ("normal answers", NORMAL), ("normal length answers", NORMAL),
    ("back to normal answers", NORMAL),
    ("how much are you saying?", "status"), ("how long are your answers?", "status"),
    ("what's your answer length?", "status"), ("are you keeping it brief?", "status"),
]
NOT_COMMANDS = [
    "be brief in the email", "what's a short answer to this?", "say more about that",
    "keep it short and tell me the weather", "tell me more", "say more", "keep it short", "make it shorter",
    "talk in your normal voice", "normal voice", "back to normal", "why are your answers so short?",
    "can you be brief about the meeting?", "give me more detail", "", "be brief be brief be brief be brief please",
]


@pytest.mark.parametrize("text,expected", SET_PHRASES)
def test_phrases(text, expected):
    assert reply_length_command(text) == expected


@pytest.mark.parametrize("text", NOT_COMMANDS)
def test_not_commands(text):
    assert reply_length_command(text) is None


@pytest.mark.parametrize("text,expected", SET_PHRASES)
def test_no_other_skill_takes_the_phrases_first(text, expected):
    found = find_skill(load_skills(SkillContext()), text)
    assert found is not None and isinstance(found[0], ReplyLengthSkill) and found[1] == expected


@pytest.mark.parametrize("text", NOT_COMMANDS)
def test_the_must_not_phrases_never_reach_this_skill(text):
    found = find_skill(load_skills(SkillContext()), text)
    assert found is None or not isinstance(found[0], ReplyLengthSkill)


def run(skill, request):
    return asyncio.run(skill.run(SkillContext(), request))


def test_spoken_replies(tmp_path):
    skill = ReplyLengthSkill(ReplyLength(tmp_path / "r.json"))
    assert run(skill, "status") == "I'm talking normally, one to three sentences."
    assert run(skill, NORMAL) == "I'm already talking normally."
    assert run(skill, BRIEF) == "Brief it is."
    assert run(skill, BRIEF) == "I'm already keeping it brief."
    assert run(skill, "status") == "I'm keeping it brief."
    assert run(skill, MORE) == "I'll say a little more."
    assert run(skill, MORE) == "I'm already saying a little more."
    assert run(skill, "status") == "I'm saying a little more, up to five sentences."
    assert run(skill, NORMAL) == "Back to normal."


def test_saved_then_loaded_after_a_restart(tmp_path):
    path = tmp_path / "data" / "r.json"
    run(ReplyLengthSkill(ReplyLength(path)), BRIEF)
    assert ReplyLength(path).level == BRIEF
    assert run(ReplyLengthSkill(ReplyLength(path)), "status") == "I'm keeping it brief."


@pytest.mark.parametrize("content", ["{not json", '{"level": "huge"}', '["brief"]', "", '{"level": 3}'])
def test_broken_file_means_normal(tmp_path, content):
    path = tmp_path / "r.json"
    path.write_text(content)
    assert ReplyLength(path).level == NORMAL


def test_missing_file_means_normal(tmp_path):
    assert ReplyLength(tmp_path / "none.json").level == NORMAL


def test_save_failure_is_said_and_the_choice_lasts_until_restart(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    setting = ReplyLength(blocker / "r.json")
    skill = ReplyLengthSkill(setting)
    assert run(skill, BRIEF) == "Brief it is, but I couldn't save it, so it'll reset when I restart."
    assert run(skill, MORE) == "I'll say a little more, but I couldn't save it, so it'll reset when I restart."
    assert setting.level == MORE


def test_unknown_level_is_refused(tmp_path):
    with pytest.raises(ValueError):
        ReplyLength(tmp_path / "r.json").set("huge")


def today_prompt(brain):
    system = SYSTEM_PROMPT.format(user_name=brain.user_name, web_search_note=WEB_SEARCH_OFF)
    if brain.owner_rules:
        system += OWNER_RULES_PROMPT.format(user_name=brain.user_name, rules=brain.owner_rules)
    if brain.office_lessons:
        system += OFFICE_LESSONS_PROMPT.format(user_name=brain.user_name, lessons=brain.office_lessons)
    return system


def test_normal_line_is_the_one_in_the_system_prompt():
    # If line 99 of SYSTEM_PROMPT is edited, the swap would silently do nothing on every level.
    assert REPLY_LENGTH_LINES[NORMAL] in SYSTEM_PROMPT.format(user_name="Dilshan", web_search_note="")


def test_prompt_line_for_each_level(tmp_path):
    setting = ReplyLength(tmp_path / "r.json")
    brain = Brain(FakeClient(), "m", reply_length=setting)
    assert brain.system == today_prompt(brain)  # normal: byte for byte today's prompt
    for level in (BRIEF, MORE):
        setting.set(level)
        system = brain.system
        assert REPLY_LENGTH_LINES[level] in system and REPLY_LENGTH_LINES[NORMAL] not in system
        assert system == today_prompt(brain).replace(REPLY_LENGTH_LINES[NORMAL], REPLY_LENGTH_LINES[level])
        assert brain.system == system  # same level, same prompt every turn, so caching holds
    setting.set(NORMAL)
    assert brain.system == today_prompt(brain)


def test_guest_prompt_is_unchanged(tmp_path):
    setting = ReplyLength(tmp_path / "r.json")
    brain = Brain(FakeClient(), "m", reply_length=setting)
    guest = brain.guest_system
    setting.set(MORE)
    assert brain.guest_system == guest


def test_phone_note_still_asks_for_one_or_two_sentences_on_more(tmp_path):
    client = FakeClient([FakeStream(["Rayleigh scattering."])])
    setting = ReplyLength(tmp_path / "r.json")
    setting.set(MORE)
    brain = Brain(client, "m", reply_length=setting)

    async def go():
        return [piece async for piece in brain.reply("why is the sky blue?", brief=True)]

    asyncio.run(go())
    sent = client.requests[0]
    assert REPLY_LENGTH_LINES[MORE] in str(sent["system"])
    assert BRIEF_NOTE in str(sent["messages"][-1]["content"])


def test_brain_uses_the_setting_the_skill_changes():
    skill = ReplyLengthSkill()
    assert skill.setup(SkillContext())
    assert skill.setting is reply_length.current()
    assert skill.setting.path != reply_length.PROJECT_ROOT / "data" / "reply_length.json"  # tests use a temp file
    brain = Brain(FakeClient(), "m")
    run(skill, BRIEF)
    assert REPLY_LENGTH_LINES[BRIEF] in brain.system
    assert ReplyLengthSkill in discover()
