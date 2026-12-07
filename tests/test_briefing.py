"""Morning briefing (#91): weather, the phone calendar, today's reminders and free time, with fakes only."""

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from arvex.phonecontext import PhoneContext
from arvex.skills import SkillContext, find_skill, load_skills
from arvex.skills.briefing import BriefingSkill, greeting, reminders_line, weather_line
from arvex.skills.reminders import ReminderBook
from arvex.store import Store
from arvex.tools.weather import Forecast, WeatherUnreachable

TZ = timezone(timedelta(hours=11))
NOW = datetime(2026, 10, 28, 8, 0, tzinfo=TZ)


class FakeWeather:
    def __init__(self, found=None, error=None, delay=0.0):
        self.found, self.error, self.delay, self.asked = found, error, delay, []

    async def forecast(self, city):
        self.asked.append(city)
        await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return self.found


SUNNY = Forecast("Melbourne, Australia", 16, "partly cloudy", 22, 11)


def phone(events=(), city="Melbourne"):
    context = PhoneContext(clock=lambda: NOW)
    context.update({"city": city, "events": [
        {"title": t, "start": s.isoformat(), "end": e.isoformat()} for t, s, e in events]})
    return context


def book(tmp_path, items=()):
    reminders = ReminderBook(Store(tmp_path / "a.db"), now=lambda: NOW.replace(tzinfo=None))
    for text, due in items:
        reminders.add(text, due)
    return reminders


def at(h, m=0):
    return NOW.replace(hour=h, minute=m)


def build(tmp_path, weather=None, context=None, items=(), city="Melbourne"):
    skill = BriefingSkill(context or PhoneContext(clock=lambda: NOW), weather or FakeWeather(SUNNY),
                          book(tmp_path, items), clock=lambda: NOW)
    assert skill.setup(SkillContext(settings=SimpleNamespace(city=city, db_path=tmp_path / "a.db")))
    return skill


@pytest.mark.parametrize("text", ["ARVEX, good morning", "good morning sir", "brief me", "give me my briefing",
                                  "morning briefing", "catch me up", "what's the plan for today?"])
def test_phrases(tmp_path, text):
    assert build(tmp_path).match(text) == "brief"


@pytest.mark.parametrize("text", ["be brief", "good morning, how are you?", "briefing on the project",
                                  "what's on today", "keep your answers brief"])
def test_other_phrases_are_left_alone(tmp_path, text):
    assert build(tmp_path).match(text) is None


async def test_the_whole_briefing(tmp_path):
    context = phone([("Stand-up", at(9, 30), at(10)), ("Dentist", at(15), at(16))])
    skill = build(tmp_path, context=context, items=[("call Mum", NOW.replace(tzinfo=None) + timedelta(hours=9)),
                                                    ("pay rent", NOW.replace(tzinfo=None) + timedelta(days=2))])
    said = await skill.run(SkillContext(), "brief")
    assert said == ("Good morning. In Melbourne it's 16 degrees and partly cloudy, with a high of 22 and a low of 11. "
                    "You have two things left today: at 9:30 a.m., Stand-up; at 3 p.m., Dentist. "
                    "One reminder today: call Mum at 5 p.m. "
                    "Today you're free until half past 9, from 10 to 3, and after 4.")
    assert "pay rent" not in said  # not today


async def test_missing_or_slow_parts_are_left_out(tmp_path, monkeypatch):
    import arvex.skills.briefing as mod

    monkeypatch.setattr(mod, "PART_TIMEOUT", 0.05)
    skill = build(tmp_path, weather=FakeWeather(SUNNY, delay=1.0))
    assert await skill.run(SkillContext(), "brief") == "Good morning."
    offline = build(tmp_path / "b", weather=FakeWeather(error=WeatherUnreachable()))
    assert await offline.run(SkillContext(), "brief") == "Good morning."
    nowhere = build(tmp_path / "c", city="")
    assert await nowhere.run(SkillContext(), "brief") == "Good morning."


async def test_the_phone_city_is_used_when_no_city_is_set(tmp_path):
    weather = FakeWeather(SUNNY)
    skill = build(tmp_path, weather=weather, context=phone(city="Colombo"), city="")
    await skill.run(SkillContext(), "brief")
    assert weather.asked == ["Colombo"]


def test_lines():
    assert greeting(at(7)) == "Good morning." and greeting(at(13)) == "Good afternoon." and \
        greeting(at(20)) == "Good evening."
    assert weather_line(SUNNY).startswith("In Melbourne it's 16 degrees")
    items = [SimpleNamespace(text=f"thing {n}", due=NOW.replace(tzinfo=None) + timedelta(hours=n)) for n in range(1, 6)]
    assert reminders_line(items, NOW) == ("5 reminders today: thing 1 at 9 a.m., thing 2 at 10 a.m. and thing 3 at "
                                          "11 a.m., and 2 more.")
    assert reminders_line([], NOW) == ""


def test_the_phrases_reach_this_skill(tmp_path):
    skills = load_skills(SkillContext(settings=SimpleNamespace(db_path=tmp_path / "a.db", city="")))
    for text in ("good morning", "brief me", "morning briefing"):
        found = find_skill(skills, text)
        assert found is not None and found[0].name == "briefing", text
    found = find_skill(skills, "be brief")
    assert found is None or found[0].name != "briefing"
