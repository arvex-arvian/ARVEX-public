"""'Any incidents?' (#1450): the reply text, the routing next to the glitches skill, no Claude, no network."""

from datetime import datetime, timedelta, timezone

import pytest

from arvex import glitches
from arvex.glitches import Glitch, GlitchLog
from arvex.skills import SkillContext, find_skill, load_skills
from arvex.skills import incidents as skill
from arvex.skills.incidents import IncidentsSkill, answer
from arvex.watch.incidents import Incident, IncidentLog

TZ = timezone(timedelta(hours=11))
NOW = datetime(2026, 11, 12, 16, 30, tzinfo=TZ)


def inc(kind, count, source="arvex", first="2026-11-12T09:00:00+11:00"):
    return Incident("inc-1", source, kind, "x", first, first, count, "open")


@pytest.mark.parametrize("text", ["any incidents", "Any incidents?", "ARVEX, what incidents are open?",
                                  "incident report", "how many incidents are open",
                                  "what incidents are open right now"])
def test_it_answers(text):
    assert IncidentsSkill().match(text) == "open"


@pytest.mark.parametrize("text", ["did anything go wrong today", "any errors today", "any glitches today",
                                  "what went wrong?", "any incidents yesterday", "report an incident now please"])
def test_it_leaves_other_questions_alone(text):
    assert IncidentsSkill().match(text) is None


@pytest.mark.parametrize("text, owner", [("did anything go wrong today", "glitches"), ("any errors today", "glitches"),
                                         ("any incidents?", "incidents"), ("incident report", "incidents")])
def test_routing_keeps_glitch_questions_with_the_glitch_skill(text, owner):
    found = find_skill(load_skills(SkillContext()), text)
    assert found is not None and found[0].name == owner


def test_none():
    assert answer([], NOW) == "No open incidents."


def test_one_and_many():
    assert answer([inc("face_closed", 1)], NOW) == "One open incident. The most frequent: face closes, once since 9."
    said = answer([inc("face_closed", 14), inc("phone_dropped", 3)], NOW)
    assert said == "Two open incidents. The most frequent: face closes, 14 times since 9."


def test_an_open_crash_is_named_first():
    said = answer([inc("warning:arvex.tts:slow", 300), inc("crash:error", 1, "lifeline")], NOW)
    assert said.startswith("Two open incidents. ARVEX crashed, once since 9. The most frequent: warnings in my voice")
    assert "300 times" in said


def test_a_crash_alone_and_an_older_day():
    said = answer([inc("crash:fatal", 2, "lifeline", "2026-11-10T09:00:00+11:00")], NOW)
    assert said == "One open incident. ARVEX hit a fatal error, twice since Tuesday."


@pytest.mark.asyncio
async def test_run_syncs_the_glitch_list_and_speaks(tmp_path, monkeypatch):
    monkeypatch.setattr(glitches, "DEFAULT_PATH", tmp_path / "glitches.jsonl")
    monkeypatch.setattr("arvex.watch.incidents.DEFAULT_PATH", tmp_path / "incidents.jsonl")
    GlitchLog().append(Glitch("2026-11-12T09:00:00+11:00", "face_closed"))
    said = await IncidentsSkill(clock=lambda: NOW).run(SkillContext(), "any incidents")
    assert said == "One open incident. The most frequent: face closes, once since 9."


@pytest.mark.asyncio
async def test_an_unreadable_list_is_never_no_incidents(monkeypatch):
    def boom(self):
        raise PermissionError

    monkeypatch.setattr(IncidentLog, "open", boom)
    monkeypatch.setattr(skill.incidents, "sync_glitches", lambda *a: 0)
    assert await IncidentsSkill(clock=lambda: NOW).run(SkillContext(), "any incidents") == skill.SAID_UNREADABLE
