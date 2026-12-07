"""The monthly Claude API cap (#223): a ledger in tmp_path, a fake clock and FakeClient. No network or key."""

import asyncio
import datetime as dt
import logging
from types import SimpleNamespace

import pytest

from arvex.brain import Brain
from arvex.brain import claude as claude_module
from arvex.skills import SkillContext, discover, run_skill
from arvex.skills.claude_spend import ClaudeSpendSkill
from arvex.spendcap import ENV, OVER, WARN, SpendCap, cap_from_env, dollars
from arvex.usage import API, FREE, MAX, UsageLedger

from .fakes import FakeClient, FakeStream

TZ = dt.timezone(dt.timedelta(hours=11))
NOW = dt.datetime(2026, 10, 28, 9, 30, tzinfo=TZ)


def ledger_with(tmp_path, *entries):
    ledger = UsageLedger(tmp_path / "usage.jsonl")
    for when, source, cost in entries:
        ledger._write(ledger.build(source=source, kind="chat", model="claude-sonnet-5-5", cost_usd=cost, now=when))
    return ledger


class Clock:
    def __init__(self, now=NOW):
        self.now = now
        self.mono = 0.0


def make_cap(tmp_path, cap, *entries, clock=None):
    clock = clock or Clock()
    return SpendCap(cap, ledger_with(tmp_path, *entries), clock=lambda: clock.now,
                    monotonic=lambda: clock.mono), clock


# ---------------------------------------------------------------- the setting


@pytest.mark.parametrize("raw, want", [("", 0.0), ("20", 20.0), ("$12.50", 12.5), (" 0 ", 0.0)])
def test_cap_from_env(monkeypatch, raw, want):
    monkeypatch.setenv(ENV, raw)
    assert cap_from_env() == want


@pytest.mark.parametrize("raw", ["lots", "-5", "nan", "inf"])
def test_bad_cap_is_no_cap_with_a_warning(monkeypatch, caplog, raw):
    monkeypatch.setenv(ENV, raw)
    with caplog.at_level(logging.WARNING):
        assert cap_from_env() == 0.0
    assert ENV in caplog.text


def test_dollars():
    assert dollars(20) == "$20" and dollars(12.5) == "$12.50" and dollars(0.004) == "$0"


# ---------------------------------------------------------------- spending and states


async def test_only_this_months_api_calls_count(tmp_path):
    cap, _ = make_cap(tmp_path, 20, (NOW, API, 3.0), (NOW, MAX, 50.0), (NOW, FREE, 0.0),
                      (NOW - dt.timedelta(days=30), API, 40.0), (NOW.replace(day=1, hour=0, minute=0), API, 2.0))
    assert await cap.spent() == pytest.approx(5.0)


async def test_states(tmp_path):
    assert await make_cap(tmp_path / "a", 20, (NOW, API, 5.0))[0].state() == "ok"
    assert await make_cap(tmp_path / "b", 20, (NOW, API, 16.0))[0].state() == WARN
    assert await make_cap(tmp_path / "c", 20, (NOW, API, 20.0))[0].state() == OVER
    assert await make_cap(tmp_path / "d", 0, (NOW, API, 999.0))[0].state() == "ok"  # no cap


async def test_warning_is_said_once_a_month(tmp_path):
    cap, clock = make_cap(tmp_path, 20, (NOW, API, 17.0))
    allowed, line = await cap.before_turn()
    assert allowed and line == "Heads up, sir: Claude has used 85 percent of this month's $20 budget."
    assert await cap.before_turn() == (True, "")
    clock.now = NOW.replace(month=11, day=20)
    clock.mono = 100.0
    cap.ledger._write(cap.ledger.build(source=API, kind="chat", model="m", cost_usd=18.0, now=clock.now))
    assert (await cap.before_turn())[1].startswith("Heads up")


async def test_over_the_cap_stops(tmp_path):
    cap, _ = make_cap(tmp_path, 10, (NOW, API, 10.5))
    allowed, line = await cap.before_turn()
    assert not allowed and "$10" in line and "until the 1st" in line


async def test_reads_are_cached_for_a_minute_and_note_spent_adds(tmp_path):
    cap, clock = make_cap(tmp_path, 10, (NOW, API, 7.0))
    assert await cap.spent() == pytest.approx(7.0)
    cap.ledger._write(cap.ledger.build(source=API, kind="chat", model="m", cost_usd=5.0, now=NOW))
    assert await cap.spent() == pytest.approx(7.0)  # cached
    cap.note_spent(3.5)
    assert await cap.state() == OVER
    clock.mono = 61.0
    assert await cap.spent() == pytest.approx(12.0)  # re-read from the ledger


async def test_a_new_month_reads_again(tmp_path):
    cap, clock = make_cap(tmp_path, 10, (NOW, API, 12.0))
    assert await cap.state() == OVER
    clock.now = NOW.replace(month=11, day=1)
    assert await cap.state() == "ok"


async def test_an_unreadable_ledger_never_blocks_chat(tmp_path, caplog):
    class Broken:
        async def summary_since(self, since):
            raise OSError("disk")

    cap = SpendCap(5, Broken(), clock=lambda: NOW)
    with caplog.at_level(logging.WARNING):
        assert await cap.before_turn() == (True, "")
    assert "OSError" in caplog.text


async def test_status_line(tmp_path):
    assert await make_cap(tmp_path / "a", 20, (NOW, API, 12.4))[0].status_line() == (
        "This month Claude has cost $12.40 on the API, out of a $20 cap. $7.60 left.")
    assert "no monthly cap" in await make_cap(tmp_path / "b", 0, (NOW, API, 1.0))[0].status_line()
    assert "paused until the 1st" in await make_cap(tmp_path / "c", 5, (NOW, API, 6.0))[0].status_line()


# ---------------------------------------------------------------- the brain


async def collect(brain, text):
    return "".join([part async for part in brain.reply(text, now=NOW.replace(tzinfo=None))])


async def test_over_the_cap_the_brain_does_not_call_claude(tmp_path):
    client = FakeClient([["Hello."]])
    cap, _ = make_cap(tmp_path, 10, (NOW, API, 11.0))
    brain = Brain(client, model="claude-sonnet-5-5", spend_cap=cap)
    said = await collect(brain, "Hi")
    assert "Claude budget of $10" in said and client.requests == [] and brain.history == []


async def test_the_warning_comes_before_the_reply(tmp_path):
    client = FakeClient([["Hello."], ["Again."]])
    cap, _ = make_cap(tmp_path, 10, (NOW, API, 8.5))
    brain = Brain(client, model="claude-sonnet-5-5", spend_cap=cap)
    assert await collect(brain, "Hi") == "Heads up, sir: Claude has used 85 percent of this month's $10 budget. Hello."
    assert await collect(brain, "Hi again") == "Again."
    assert len(client.requests) == 2


async def test_without_a_cap_nothing_changes(tmp_path):
    client = FakeClient([["Hello."]])
    assert await collect(Brain(client, model="claude-sonnet-5-5"), "Hi") == "Hello."


async def test_each_reply_adds_its_cost_straight_away(tmp_path, monkeypatch):
    class Paid(FakeStream):
        async def get_final_message(self):
            usage = SimpleNamespace(input_tokens=1_000_000, output_tokens=0, cache_read_input_tokens=0,
                                    cache_creation_input_tokens=0)
            return SimpleNamespace(stop_reason="end_turn", stop_details=None, content=[], usage=usage,
                                   model="claude-sonnet-5-5")

    ledger = UsageLedger(tmp_path / "live.jsonl")
    monkeypatch.setattr(claude_module, "usage_ledger", ledger)
    cap, _ = make_cap(tmp_path, 10, (NOW, API, 7.0))
    brain = Brain(FakeClient([Paid(["Hello."])]), model="claude-sonnet-5-5", spend_cap=cap)
    await collect(brain, "Hi")
    await ledger.flush()
    assert await cap.spent() == pytest.approx(9.0)  # $2 per million Sonnet input tokens


# ---------------------------------------------------------------- the voice question


def test_found_automatically():
    assert any(c.__name__ == "ClaudeSpendSkill" for c in discover())


@pytest.mark.parametrize("text", ["How much have I spent on Claude this month?", "ARVEX, what's my Claude budget?",
                                  "how much has Claude cost me", "Claude spending", "how much did I spend on the API"])
def test_questions_match(text):
    assert ClaudeSpendSkill().match(text)


@pytest.mark.parametrize("text", ["how much have I spent on groceries", "ask Claude about my budget",
                                  "what's my budget for the trip"])
def test_other_questions_do_not(text):
    assert ClaudeSpendSkill().match(text) is None


def test_answer_uses_the_brains_cap(tmp_path):
    cap, _ = make_cap(tmp_path, 20, (NOW, API, 12.4))
    ctx = SkillContext(assistant=SimpleNamespace(brain=SimpleNamespace(spend_cap=cap)))
    skill = ClaudeSpendSkill()

    async def go():
        return [p async for p in run_skill(skill, ctx, skill.match("Claude budget"))]

    assert asyncio.run(go()) == ["This month Claude has cost $12.40 on the API, out of a $20 cap. $7.60 left."]
