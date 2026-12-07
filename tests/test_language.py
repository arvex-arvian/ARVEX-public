"""ARVEX replies in English, Sinhala, or the language of the latest message (#73)."""

import datetime as dt
import logging

import pytest

from arvex.brain import (
    BACKUP_PROMPT,
    LANGUAGE_LINES,
    LANGUAGE_NOTES,
    OFFICE_LESSONS_PROMPT,
    OWNER_RULES_PROMPT,
    REPLY_LENGTH_LINES,
    SAID_CLAUDE_DOWN,
    SYSTEM_PROMPT,
    WEB_SEARCH_OFF,
    Brain,
)
from arvex.language import AUTO, EN, SI, normalise
from arvex.local_persona import local_prompt
from arvex.reply_length import BRIEF, MORE, NORMAL, ReplyLength

from .fakes import FakeClient, FakeStream
from .test_brain_backup import connection_error
from .test_providers import FakeProvider

NOW = dt.datetime(2026, 11, 6, 15, 30)
ENGLISH_LINE = "Reply in plain spoken English."


def today_prompt(brain):
    system = SYSTEM_PROMPT.format(user_name=brain.user_name, web_search_note=WEB_SEARCH_OFF)
    if brain.owner_rules:
        system += OWNER_RULES_PROMPT.format(user_name=brain.user_name, rules=brain.owner_rules)
    if brain.office_lessons:
        system += OFFICE_LESSONS_PROMPT.format(user_name=brain.user_name, lessons=brain.office_lessons)
    return system


@pytest.fixture
def setting(tmp_path):
    return ReplyLength(tmp_path / "r.json")


@pytest.mark.parametrize("value,expected", [
    ("en", EN), ("si", SI), ("auto", AUTO), (" SI ", SI), ("Auto", AUTO),
    ("xx", EN), ("sinhala", EN), ("", EN), (None, EN),
])
def test_normalise(value, expected):
    assert normalise(value) == expected


def test_an_unknown_value_is_logged_once(caplog):
    with caplog.at_level(logging.DEBUG, logger="arvex.language"):
        normalise("xx")
        normalise(None)
        normalise("")
    assert len(caplog.records) == 1
    assert caplog.records[0].levelno == logging.DEBUG  # it may hold heard words once #286 lands


def test_english_line_is_the_one_in_the_system_prompt():
    # If the English line of SYSTEM_PROMPT is reworded, the swap would silently do nothing for si and auto.
    formatted = SYSTEM_PROMPT.format(user_name="Dilshan", web_search_note="")
    assert LANGUAGE_LINES[EN] in formatted
    assert formatted.count(LANGUAGE_LINES[EN]) == 1
    assert REPLY_LENGTH_LINES[NORMAL] in formatted


def test_english_is_byte_for_byte_todays_prompt(setting):
    default = Brain(FakeClient(), "m", reply_length=setting)
    english = Brain(FakeClient(), "m", reply_length=setting, language=EN)
    assert default.language == EN
    assert default.system == english.system == today_prompt(default)


def test_unknown_language_falls_back_to_english(setting):
    brain = Brain(FakeClient(), "m", reply_length=setting, language="fr")
    assert brain.language == EN
    assert brain.system == today_prompt(brain)


def test_a_bad_value_set_at_runtime_counts_as_english(setting):
    brain = Brain(FakeClient(), "m", reply_length=setting)
    brain.language = "klingon"
    assert brain.system == today_prompt(brain)


def test_sinhala_prompt(setting):
    brain = Brain(FakeClient(), "m", reply_length=setting, language=SI)
    system = brain.system
    assert ENGLISH_LINE not in system
    assert "spoken Sinhala, in Sinhala script" in system
    assert "not textbook" in system
    assert "Never use markdown, bullet points, headings, emoji, code blocks or URLs." in system
    assert "Chrome, email, Wi-Fi" in system
    assert "numbers and times the way people say them" in system
    assert "Tool names and arguments stay in English" in system
    assert "latest user message" not in system  # that's auto only
    # Only the language line changes and the note is added: name, length, tool, memory rules stay as they are.
    assert system == today_prompt(brain).replace(LANGUAGE_LINES[EN], LANGUAGE_LINES[SI]) + LANGUAGE_NOTES[SI]
    assert "You are ARVEX" in system and REPLY_LENGTH_LINES[NORMAL] in system


def test_auto_prompt(setting):
    brain = Brain(FakeClient(), "m", reply_length=setting, language=AUTO)
    system = brain.system
    assert ENGLISH_LINE not in system
    assert "language of the latest user message" in system
    assert "Singlish" in system and "English gets plain spoken English" in system
    assert "Decide the language from the latest message only" in system
    assert "Tool names and arguments stay in English" in system
    assert system == today_prompt(brain).replace(LANGUAGE_LINES[EN], LANGUAGE_LINES[AUTO]) + LANGUAGE_NOTES[AUTO]


def test_language_switch_at_runtime_takes_effect_on_the_next_prompt(setting):
    brain = Brain(FakeClient(), "m", reply_length=setting)
    english = brain.system
    brain.language = SI
    assert LANGUAGE_LINES[SI] in brain.system
    assert brain.system == brain.system  # same language, same prompt every turn, so caching holds
    brain.language = EN
    assert brain.system == english


@pytest.mark.parametrize("lang", [SI, AUTO])
@pytest.mark.parametrize("level", [BRIEF, NORMAL, MORE])
def test_language_and_reply_length_both_apply(setting, lang, level):
    setting.set(level)
    brain = Brain(FakeClient(), "m", reply_length=setting, language=lang)
    system = brain.system
    assert REPLY_LENGTH_LINES[level] in system
    assert LANGUAGE_LINES[lang] in system and ENGLISH_LINE not in system


def test_guest_prompt_is_the_same_in_every_language(setting):
    brain = Brain(FakeClient(), "m", reply_length=setting)
    guest = brain.guest_system
    for lang in (SI, AUTO):
        brain.language = lang
        assert brain.guest_system == guest


async def test_sinhala_prompt_is_what_claude_gets(setting):
    client = FakeClient([["හොඳින් සර්."]])
    brain = Brain(client, "m", reply_length=setting, language=SI)
    reply = "".join([p async for p in brain.reply("Hi ARVEX, kohomada?", now=NOW)]).strip()
    assert reply == "හොඳින් සර්."
    assert LANGUAGE_LINES[SI] in str(client.requests[0]["system"])
    assert brain.history[-1] == {"role": "assistant", "content": "හොඳින් සර්."}  # Sinhala script kept as is


@pytest.mark.parametrize("lang", [SI, AUTO])
async def test_sinhala_skips_the_english_only_local_brain(setting, lang):
    client = FakeClient([["හොඳින් සර්."]])
    local = FakeProvider("Very well, sir.")
    brain = Brain(client, "m", reply_length=setting, backup=local, local_first=True, language=lang)
    reply = "".join([p async for p in brain.reply("how are you?", now=NOW)]).strip()
    assert reply == "හොඳින් සර්."
    assert local.calls == []
    assert brain.turns_by_brain == {"local": 0, "claude": 1}


async def test_english_still_uses_the_local_brain(setting):
    client = FakeClient([["Claude here."]])
    local = FakeProvider("Very well, sir.")
    brain = Brain(client, "m", reply_length=setting, backup=local, local_first=True)
    reply = "".join([p async for p in brain.reply("how are you?", now=NOW)]).strip()
    assert reply == "Very well, sir."
    assert client.requests == []


@pytest.mark.parametrize("lang", [SI, AUTO])
async def test_the_backup_brain_stays_english_for_now(setting, lang):
    # Known limit, recorded on #286: the backup prompt and its notices are English only. Change this test
    # when the backup learns Sinhala, which must happen before #286 lets Dilshan pick si or auto.
    client = FakeClient([FakeStream([], error=connection_error())])
    backup = FakeProvider("Four.")
    brain = Brain(client, "m", reply_length=setting, backup=backup, language=lang)
    reply = "".join([p async for p in brain.reply("Two plus two?", now=NOW)]).strip()
    assert reply == SAID_CLAUDE_DOWN.strip() + " Four."
    system = backup.calls[0][0]
    assert system == local_prompt(BACKUP_PROMPT, brain.user_name, NORMAL)
    assert LANGUAGE_LINES[lang] not in system
