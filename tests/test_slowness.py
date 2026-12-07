"""The "Why slow?" record and card: what made a reply slow, and why. No mic, speakers or API key."""

import time
from types import SimpleNamespace

import pytest

from arvex.assistant import TurnTiming
from arvex.phone_dashboard import slow_replies
from arvex.skills import SkillContext, discover
from arvex.skills.why_slow import SAID_NONE, SAID_SHOWN, WhySlowSkill
from arvex.slowness import KEEP, Reply, SpeedLog, explain

from .fakes import RecordingHub


def reply(total, steps, what="brain", cpu=20.0, failed=False):
    return Reply(0.0, total, steps, what, cpu, failed)


# --- reasons -----------------------------------------------------------------------------------------------------

def test_a_quick_reply_is_not_slow():
    r = reply(1.4, {"stt": 0.4, "brain": 0.6, "voice": 0.4})
    assert not r.slow and explain(r) == "Quick: nothing held it up."


def test_the_slowest_step_is_named_with_its_time():
    assert explain(reply(4.2, {"stt": 0.5, "brain": 3.1, "voice": 0.6})).startswith(
        "The AI service took 3.1 s to start answering")
    assert explain(reply(3.5, {"stt": 2.8, "brain": 0.4, "voice": 0.3})).startswith(
        "Turning your speech into text took 2.8 s.")
    assert explain(reply(2.0, {"brain": 0.2, "voice": 1.8})).startswith("The voice took 1.8 s")
    assert explain(reply(2.6, {"skill": 2.4}, what="pc_health")).startswith("The pc health command took 2.4 s")


def test_one_slow_step_counts_even_when_the_total_is_under_the_limit():
    assert reply(2.0, {"brain": 0.2, "voice": 1.8}).slow


def test_a_busy_cpu_is_named_as_a_cause():
    text = explain(reply(4.0, {"stt": 3.0, "brain": 1.0}, cpu=93.4))
    assert "CPU was 93% busy" in text and "A long sentence" not in text


def test_a_failed_brain_says_the_service_didnt_answer():
    r = reply(0.5, {"brain": 0.5}, failed=True)
    assert r.slow and "didn't answer" in explain(r)


# --- the record --------------------------------------------------------------------------------------------------

def test_the_log_keeps_the_newest_and_finds_the_last_slow_one():
    log = SpeedLog(cpu=lambda: 10.0, clock=lambda: 0.0)
    log.add(5.0, {"brain": 4.5})
    log.add(1.0, {"brain": 0.5})
    assert [r.total for r in log.recent()] == [1.0, 5.0]
    assert log.last_slow().total == 5.0
    for _ in range(KEEP + 5):
        log.add(1.0, {"brain": 0.5})
    assert len(log.recent()) == KEEP and log.last_slow() is None


def test_turn_timing_records_the_steps_once():
    log = SpeedLog(cpu=lambda: None)
    now = time.monotonic()
    timing = TurnTiming(now - 3.0, now - 2.0, speed=log, what=lambda: "brain")
    timing.started = now - 2.0
    timing.first_words = now - 0.5
    timing.log_voice()
    timing.record(voiced=False)  # already recorded at the first word
    (r,) = log.recent()
    assert set(r.steps) == {"stt", "brain", "voice"}
    assert r.steps["stt"] == pytest.approx(1.0, abs=0.1) and r.steps["brain"] == pytest.approx(1.5, abs=0.1)
    assert r.total == pytest.approx(3.0, abs=0.1)


def test_a_skill_turn_is_timed_as_the_skill():
    log = SpeedLog(cpu=lambda: None)
    timing = TurnTiming(None, None, speed=log, what=lambda: "weather")
    timing.record(voiced=False)
    assert set(log.recent()[0].steps) == {"skill"} and log.recent()[0].what == "weather"


def test_the_phone_dashboard_gets_times_and_reasons_only():
    log = SpeedLog(cpu=lambda: 50.0, clock=lambda: 0.0)
    log.add(4.0, {"stt": 0.5, "brain": 3.5})
    (row,) = slow_replies(log)
    assert set(row) == {"time", "total", "steps", "what", "cpu", "slow", "slowest", "reason"}
    assert row["slow"] is True and row["slowest"] == "brain" and row["cpu"] == 50
    assert slow_replies(None) == []


# --- the voice command -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["why are you slow?", "Why are you so slow", "what's slowing you down?",
                                  "what made that slow", "why was that slow", "what is making you slow",
                                  "can you tell me why are you slow"])
def test_the_question_is_matched(text):
    assert WhySlowSkill().match(text) == "ask"


@pytest.mark.parametrize("text", ["show what's slow", "show me the why slow card"])
def test_the_card_request_is_matched(text):
    assert WhySlowSkill().match(text) == "show"


@pytest.mark.parametrize("text", ["are you slow today", "how fast are you today", "why is the sky blue",
                                  "what is slowing down the economy", "why is my internet slow at home"])
def test_other_questions_are_left_alone(text):
    assert WhySlowSkill().match(text) is None


def test_found_by_discovery_and_no_other_skill_takes_the_phrases():
    assert WhySlowSkill in discover()
    for cls in discover():
        if cls is WhySlowSkill:
            continue
        try:
            other = cls()
        except TypeError:
            continue
        for text in ["why are you slow", "whats slowing you down", "show whats slow"]:
            assert other.match(text) is None, (cls.__name__, text)


async def test_it_says_the_last_slow_reply_and_shows_the_card():
    log = SpeedLog(cpu=lambda: 20.0)
    log.add(4.2, {"stt": 0.5, "brain": 3.1, "voice": 0.6})
    log.add(1.2, {"brain": 0.6, "voice": 0.6})
    hub = RecordingHub()
    ctx = SkillContext(hub=hub, assistant=SimpleNamespace(speed=log))
    said = await WhySlowSkill().run(ctx, "ask")
    assert said.startswith("My last slow reply took 4.2 seconds. The AI service took 3.1 s")
    (card,) = hub.of_type("list")
    assert card["name"] == "Why slow?" and card["items"][0]["text"].startswith("OK 1.2 s")
    assert card["items"][1]["done"] is False
    assert await WhySlowSkill().run(ctx, "show") == SAID_SHOWN


async def test_nothing_timed_or_nothing_slow():
    log = SpeedLog(cpu=lambda: 20.0)
    ctx = SkillContext(hub=RecordingHub(), assistant=SimpleNamespace(speed=log))
    assert await WhySlowSkill().run(ctx, "ask") == SAID_NONE
    log.add(1.1, {"brain": 0.5})
    assert await WhySlowSkill().run(ctx, "ask") == ("Nothing has been slow lately. "
                                                     "My last reply took 1.1 seconds to my first word.")
