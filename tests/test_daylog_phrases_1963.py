"""Dilshan's own words for the daily log (#1963): "Start keeping a daily logs" reached Claude, which said it had no
way to. Each wording here gets the same spoken consent question as "turn on the daily log"."""

from __future__ import annotations

import pytest

from arvex import daylog as dl
from arvex.skills import SkillContext, find_skill, load_skills

from .test_skill_daily_log import memory, meta, office  # noqa: F401  (fixtures)

HIS_WORDS = ["start keeping a daily log", "Start keeping a daily logs.", "keep a daily log", "log our chats",
             "remember our chats each day", "Remember our conversations every day.", "turn daily logging on",
             "switch on daily logging"]


@pytest.mark.parametrize("text", HIS_WORDS)
def test_his_words_turn_the_log_on(text):
    assert dl.log_command(text) == ("on", None)


@pytest.mark.parametrize("text", ["turn daily logging", "turn daily logging off", "log our chats to a file",
                                  "do you log our chats", "remember our chats", "log a bug about the desk",
                                  "remember that the desk is slow"])
def test_near_misses_are_not_on(text):
    command = dl.log_command(text)
    assert command is None or command[0] != "on"


async def test_each_wording_goes_to_the_daily_log_and_tickets_and_memory_keep_theirs(memory):  # noqa: F811
    skills = load_skills(SkillContext(memory=memory))
    try:
        for text in ("remember our chats each day", "log our chats", "start keeping a daily logs"):
            assert find_skill(skills, text)[0].name == "daily_log", text
        assert find_skill(skills, "log a bug about the desk")[0].name == "office_tickets"
        found = find_skill(skills, "remember that the desk is slow")  # Claude's remember tool, as before
        assert found is None or found[0].name != "daily_log"
    finally:
        for skill in skills:
            await skill.close()


async def test_start_keeping_a_daily_logs_then_yes_turns_it_on(office, memory):  # noqa: F811
    assistant, hub, brain, skill, say = office
    assert await say("Start keeping a daily logs") == dl.SAID_DAYLOG_ASK.format(days=90)
    assert await meta(memory) is None  # nothing until the yes
    assert await say("yes") == dl.SAID_DAYLOG_ON
    assert await meta(memory) == "1"
