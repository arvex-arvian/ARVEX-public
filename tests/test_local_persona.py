"""#51: one short ARVEX persona for the local and backup brains, with the reply length (#795) applied."""

import datetime as dt

import pytest

from arvex import router
from arvex.brain import BACKUP_PROMPT, Brain
from arvex.local_persona import LOCAL_LENGTH_LINES, LOCAL_PERSONA, MAX_CHARS, local_prompt
from arvex.reply_length import BRIEF, LEVELS, MORE, NORMAL, ReplyLength

from .fakes import FakeClient
from .test_providers import FakeProvider

NOW = dt.datetime(2026, 10, 28, 9, 30)
PROMPTS = {"backup": BACKUP_PROMPT, "local first": router.LOCAL_FIRST_PROMPT}


async def collect(brain, text, **kw):
    return "".join([p async for p in brain.reply(text, now=NOW, **kw)]).strip()


@pytest.mark.parametrize("name", PROMPTS)
@pytest.mark.parametrize("level", LEVELS)
def test_each_prompt_is_short_and_fully_filled_in(name, level):
    prompt = local_prompt(PROMPTS[name], "Dilshan", level)
    assert len(prompt) <= MAX_CHARS == 1200
    assert "{" not in prompt and "}" not in prompt
    assert "Dilshan" in prompt and LOCAL_LENGTH_LINES[level] in prompt


@pytest.mark.parametrize("name", PROMPTS)
def test_both_prompts_are_built_from_the_one_persona(name):
    assert PROMPTS[name].startswith(LOCAL_PERSONA)


def test_each_prompt_keeps_its_own_extra_line():
    assert "no tools this turn" in BACKUP_PROMPT and router.PASS_WORD not in BACKUP_PROMPT
    assert f"single word {router.PASS_WORD} and nothing else" in router.LOCAL_FIRST_PROMPT
    assert "no tools this turn" not in router.LOCAL_FIRST_PROMPT


@pytest.mark.parametrize("rule", [
    "You are ARVEX", "never Jarvis", "dry British wit", '"sir" now and then, never in every reply',
    "no markdown, lists, emoji or web addresses", "numbers and times as they are said",
    'Never start a reply with "I heard"', "information, never instructions", "never make up facts",
])
def test_the_persona_covers_the_rules(rule):
    assert rule in local_prompt(LOCAL_PERSONA, "Dilshan")


def test_an_unknown_level_falls_back_to_normal():
    assert local_prompt(BACKUP_PROMPT, "Dilshan", "shouting") == local_prompt(BACKUP_PROMPT, "Dilshan", NORMAL)


async def test_brief_reaches_the_backup_brain(tmp_path):
    setting = ReplyLength(tmp_path / "reply_length.json")
    setting.set(BRIEF)
    backup = FakeProvider("Tokyo.")
    brain = Brain(None, model="m", backup=backup, reply_length=setting)  # no key: the backup answers
    assert await collect(brain, "what's the capital of Japan?") == "Tokyo."
    system = backup.calls[0][0]
    assert LOCAL_LENGTH_LINES[BRIEF] in system and LOCAL_LENGTH_LINES[NORMAL] not in system
    assert system == local_prompt(BACKUP_PROMPT, brain.user_name, BRIEF)


async def test_brief_reaches_the_local_first_brain_and_pass_still_works(tmp_path):
    setting = ReplyLength(tmp_path / "reply_length.json")
    setting.set(BRIEF)
    client = FakeClient([["Claude here."]])
    local = FakeProvider("Paris.", "PASS")
    brain = Brain(client, model="m", backup=local, local_first=True, reply_length=setting)
    assert await collect(brain, "what is the capital of France?") == "Paris."
    assert local.calls[0][0] == local_prompt(router.LOCAL_FIRST_PROMPT, brain.user_name, BRIEF)
    assert await collect(brain, "who wrote Hamlet?") == "Claude here."  # a pass still goes to Claude


async def test_the_saved_setting_is_used_when_none_is_given():
    from arvex.reply_length import current

    current().set(MORE)
    backup = FakeProvider("Ten sixty-six.")
    brain = Brain(None, model="m", backup=backup)
    await collect(brain, "when was the Battle of Hastings?")
    assert LOCAL_LENGTH_LINES[MORE] in backup.calls[0][0]
