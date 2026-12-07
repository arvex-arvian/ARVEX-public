"""The phone calendar voice commands (#123): spoken lines, matching and forget. A fake clock, no phone."""

import datetime as dt

import pytest

from arvex.phonecontext import PhoneContext
from arvex.skills import SkillContext, find_skill, load_skills
from arvex.skills.phone import PhoneSkill
from arvex.skills.phone_context import CLEAR, FORGOTTEN, NO_CITY, NO_DATA, NOTHING_TO_FORGET, PhoneContextSkill
from arvex.tools import Tier

COLOMBO = dt.timezone(dt.timedelta(hours=5, minutes=30))
MORNING = dt.datetime(2026, 10, 27, 8, 0, tzinfo=COLOMBO)


class Clock:
    def __init__(self):
        self.now = MORNING

    def __call__(self):
        return self.now


def at(hour, minute=0):
    return dt.datetime(2026, 10, 27, hour, minute, tzinfo=COLOMBO).isoformat()


def timed(title, start, end):
    return {"title": title, "start": start, "end": end, "all_day": False}


@pytest.fixture
def skill():
    return PhoneContextSkill(PhoneContext(clock=Clock()))


async def say(skill, text):
    request = skill.match(text)
    assert request is not None, text
    return await skill.run(SkillContext(), request)


@pytest.mark.parametrize("text", ["what's on today", "What's on today?", "whats on for today", "what is on today",
                                  "ARVEX, what's my day look like?", "what does my day look like today",
                                  "where am I", "Where am I right now?", "which city am I in",
                                  "forget my phone calendar", "clear my phone's calendar",
                                  "delete the iPhone calendar"])
def test_it_matches_its_phrases(skill, text):
    assert skill.match(text) is not None


@pytest.mark.parametrize("text", ["what's on my clipboard", "what's on my calendar today", "what's on TV today",
                                  "forget my phones", "where am I going for lunch tomorrow", "what's the weather"])
def test_it_leaves_other_requests_alone(skill, text):
    assert skill.match(text) is None


def test_no_other_skill_takes_these_phrases_first():
    skills = load_skills(SkillContext())
    for text in ("what's on today", "what's my day look like", "where am I", "forget my phone calendar"):
        assert find_skill(skills, text)[0].name == "phone_context", text
    # "forget my phones" (unpair) stays with the phone skill, which is off unless ARVEX_PHONE is on.
    assert PhoneSkill().match("forget my phone calendar") is None
    assert PhoneSkill().match("forget my phones") == "forget"


async def test_no_data_says_to_run_the_shortcut(skill):
    assert await say(skill, "what's on today") == NO_DATA
    assert await say(skill, "where am I") == NO_DATA
    assert NO_DATA == "Nothing from your phone yet. Run the ARVEX context Shortcut on your iPhone."


async def test_no_events_is_a_clear_day(skill):
    skill.context.update({"city": "Colombo", "events": []})
    assert await say(skill, "what's on today") == CLEAR == "Your calendar's clear today."


async def test_events_are_read_all_day_first_then_in_time_order(skill):
    skill.context.update({"city": "Colombo", "events": [
        timed("Dentist", at(15), at(15, 30)),
        timed("Standup", at(9, 30), at(10)),
        {"title": "Diwali", "start": "2026-10-27", "end": "2026-10-28", "all_day": True},
    ]})
    assert await say(skill, "what's on today") == (
        "You have three things left today: all day, Diwali; at 9:30 a.m., Standup; at 3 p.m., Dentist.")


async def test_only_five_are_read_then_and_n_more(skill):
    skill.context.update({"city": "", "events": [timed(f"Call {n}", at(9 + n), at(9 + n, 30)) for n in range(8)]})
    line = await say(skill, "what's my day look like")
    assert line.startswith("You have eight things left today: at 9 a.m., Call 0;")
    assert "Call 4" in line and "Call 5" not in line
    assert line.endswith(", and three more.")


async def test_ended_events_are_skipped_and_one_in_progress_says_now(skill):
    skill.context.update({"city": "", "events": [timed("Breakfast", at(7), at(7, 30)),
                                                 timed("Gym", at(7, 45), at(8, 45))]})
    assert await say(skill, "what's on today") == "You have one thing left today: now until 8:45 a.m., Gym."
    skill.context.clock.now = MORNING.replace(hour=9)
    assert await say(skill, "what's on today") == "That's everything on your calendar for today."


async def test_where_am_i(skill):
    skill.context.update({"city": "Colombo", "events": []})
    assert await say(skill, "where am I") == "Your phone says you're in Colombo."
    skill.context.update({"city": "6.9271, 79.8612", "events": []})
    assert await say(skill, "where am I") == NO_CITY


async def test_forget_my_phone_calendar(skill):
    assert await say(skill, "forget my phone calendar") == NOTHING_TO_FORGET
    skill.context.update({"city": "Colombo", "events": [timed("Standup", at(9), at(10))]})
    assert await say(skill, "forget my phone calendar") == FORGOTTEN
    assert skill.context.today() is None
    assert await say(skill, "what's on today") == NO_DATA


async def test_yesterdays_send_is_gone_after_midnight(skill):
    skill.context.update({"city": "Colombo", "events": [timed("Standup", at(9), at(10))]})
    skill.context.clock.now = MORNING + dt.timedelta(days=1)
    assert await say(skill, "what's on today") == NO_DATA


def test_commands_are_safe_and_not_for_guests(skill):
    assert all(skill.tier_for(r) == Tier.SAFE for r in ("today", "where", "forget"))
    assert skill.guest_ok is False  # a guest voice never hears Dilshan's calendar
