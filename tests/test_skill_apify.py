"""Apify earnings by voice (#1073): fake Apify, the cache on disk, no network and no real token."""

import datetime as dt
import logging
from types import SimpleNamespace

import pytest

from arvex.shop import apify as ap
from arvex.skills import SkillContext
from arvex.skills.apify import CANT_READ, FAILED, NO_API, NOT_CONNECTED, ApifySkill
from tests.test_shop_apify import TOKEN, FakeSession, answer

NOW = dt.datetime(2026, 11, 1, 9, 30)  # November: "this month" is 2026-11, "last month" 2026-10
SO_FAR = "Apify made about $12.40 so far this month."
NOT_FINAL = "Apify made about $12.40 last month, not final yet."


@pytest.fixture(autouse=True)
def no_env_token(monkeypatch):
    monkeypatch.delenv("APIFY_TOKEN", raising=False)


def make(tmp_path, client=None, now=NOW):
    ctx = SkillContext(settings=SimpleNamespace(db_path=tmp_path / "arvex.db"))
    skill = ApifySkill(client=client, clock=lambda: now)
    assert skill.setup(ctx)
    assert skill.cache.path == tmp_path / "earning" / "apify.json"
    return skill, ctx


def fake(this=None, last=None, error=None):
    months = {}
    if this is not None:
        months["2026-11"] = ap.MonthEarnings("2026-11", this, False)
    if last is not None:
        months["2026-10"] = ap.MonthEarnings("2026-10", last, False)
    return ap.FakeApify(months, error=error)


async def say(skill, ctx, text):
    request = skill.match(text)
    assert request is not None, text
    return await skill.run(ctx, request)


# --- matching ---


@pytest.mark.parametrize("text, which", [
    ("ARVEX, how much did Apify make this month?", "this"),
    ("how much has Apify made this month", "this"),
    ("How much has Apify earned so far this month?", "this"),
    ("how much did apify make this month so far", "this"),
    ("how much did Apify make last month?", "last"),
    ("Arvex, can you tell me how much Apify earned last month", "last"),
])
def test_phrases(tmp_path, text, which):
    skill, _ = make(tmp_path)
    assert skill.match(text) == which


@pytest.mark.parametrize("text", [
    "how are sales?", "any sales today?", "how much did Gumroad make this month?", "how much did I make this month",
    "how much did Apify make", "how much did Apify make in March", "what is Apify", "run the Apify check now",
])
def test_other_money_questions_are_left_alone(tmp_path, text):
    skill, _ = make(tmp_path)
    assert skill.match(text) is None


def test_no_tools_so_claude_never_sees_the_token_or_the_amounts(tmp_path):
    skill, _ = make(tmp_path)
    assert skill.tools() == []


# --- not connected ---


async def test_without_an_export_it_says_where_to_save_one(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    skill, ctx = make(tmp_path)
    assert NOT_CONNECTED == "I don't have an Apify export yet; save it to data/earning/apify."  # the spec's words
    assert await say(skill, ctx, "how much did Apify make this month?") == NOT_CONNECTED
    assert not skill.cache.path.exists() and "error" not in caplog.text.lower()
    with pytest.raises(ap.NotConnected):
        await skill.check("2026-10")


async def test_an_injected_http_client_still_sends_the_token_in_the_header_only(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    session = FakeSession(answer(10, 0, "2026-11"))
    skill, ctx = make(tmp_path, ap.HttpApify(TOKEN, lambda: session, today=lambda: NOW.date()))
    assert await say(skill, ctx, "how much did Apify make this month?") == "Apify made about $8.00 so far this month."
    assert session.requests[0][2] == {"Authorization": f"Bearer {TOKEN}"}
    skill.client = ap.HttpApify(TOKEN, lambda: FakeSession(status=500), today=lambda: NOW.date())
    skill.cache.path.unlink()
    assert await say(skill, ctx, "how much did Apify make last month?") == CANT_READ
    assert TOKEN not in caplog.text


async def test_an_apify_without_the_earnings_call_says_so_not_cant_reach(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    skill, ctx = make(tmp_path, ap.HttpApify(TOKEN, lambda: FakeSession(status=404), today=lambda: NOW.date()))
    assert await say(skill, ctx, "how much did Apify make this month?") == NO_API
    assert not skill.cache.path.exists() and TOKEN not in caplog.text
    with pytest.raises(ap.NoEarningsApi):
        await skill.check("2026-10")


# --- the lines ---


async def test_this_month_so_far_and_nothing(tmp_path):
    skill, ctx = make(tmp_path, fake(this=1240))
    assert await say(skill, ctx, "how much did Apify make this month?") == SO_FAR
    skill, ctx = make(tmp_path / "b", fake())
    assert await say(skill, ctx, "how much did Apify make this month?") == "Apify made nothing so far this month."


async def test_last_month_before_and_after_the_invoice(tmp_path):
    skill, ctx = make(tmp_path, fake(last=1240))
    assert await say(skill, ctx, "how much did Apify make last month?") == NOT_FINAL
    final = ap.FakeApify({"2026-10": ap.MonthEarnings("2026-10", 1240, True)})
    skill, ctx = make(tmp_path / "b", final, now=dt.datetime(2026, 11, 14, 10, 0))
    line = await say(skill, ctx, "how much did Apify make last month?")
    assert line == "Apify made about $12.40 last month."
    skill, ctx = make(tmp_path / "c", fake())
    line = await say(skill, ctx, "how much did Apify make last month?")
    assert line == "Apify made nothing last month, not final yet."
    nothing_final = ap.FakeApify({"2026-10": ap.MonthEarnings("2026-10", 0, True)})
    skill, ctx = make(tmp_path / "d", nothing_final)
    assert await say(skill, ctx, "how much did Apify make last month?") == "Apify made nothing last month."


async def test_the_year_turns_over(tmp_path):
    client = ap.FakeApify({"2025-12": ap.MonthEarnings("2025-12", 100, False)})
    skill, ctx = make(tmp_path, client, now=dt.datetime(2026, 1, 2, 9, 0))
    line = await say(skill, ctx, "how much did Apify make last month?")
    assert line == "Apify made about $1.00 last month, not final yet."
    assert client.calls == ["2025-12"]


# --- the cache and Apify being down ---


async def test_a_value_under_an_hour_old_is_not_fetched_again(tmp_path):
    client = fake(this=1240)
    skill, ctx = make(tmp_path, client)
    await say(skill, ctx, "how much did Apify make this month?")
    await say(skill, ctx, "how much did Apify make this month?")
    assert client.calls == ["2026-11"]
    skill.clock = lambda: NOW + dt.timedelta(hours=1)
    await say(skill, ctx, "how much did Apify make this month?")
    assert client.calls == ["2026-11", "2026-11"]
    assert skill.cache.get("2026-11").fetched_at == NOW + dt.timedelta(hours=1)


async def test_when_apify_is_down_the_last_value_answers(tmp_path):
    client = fake(this=1240)
    skill, ctx = make(tmp_path, client)
    await say(skill, ctx, "how much did Apify make this month?")
    client.error = ap.EarningsUnavailable("down")
    skill.clock = lambda: NOW + dt.timedelta(hours=2)
    assert await say(skill, ctx, "how much did Apify make this month?") == (
        "I couldn't read the Apify export. Last I saw, it had made about $12.40 this month.")
    assert await say(skill, ctx, "how much did Apify make last month?") == CANT_READ  # nothing saved for October


async def test_an_unexpected_error_is_one_short_line_with_the_type_logged(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    skill, ctx = make(tmp_path, fake(error=RuntimeError(f"boom {TOKEN}")))
    assert await say(skill, ctx, "how much did Apify make this month?") == FAILED
    assert "RuntimeError" in caplog.text and TOKEN not in caplog.text


async def test_a_cache_that_cannot_be_written_still_answers(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    skill, ctx = make(tmp_path, fake(this=1240))
    skill.cache.path.parent.mkdir(parents=True)
    skill.cache.path.mkdir()  # a folder where the file should be: the write fails
    assert await say(skill, ctx, "how much did Apify make this month?") == SO_FAR
    assert "cache could not be written" in caplog.text


# --- the autopilot's check ---


async def test_check_caches_the_month_and_names_it_without_the_amount(tmp_path):
    client = fake(last=1240)
    skill, ctx = make(tmp_path, client)
    line = await skill.check(skill.month_for("last"))
    assert line == "October's first numbers are in; ask me how much Apify made last month"
    assert client.calls == ["2026-10"]
    assert await say(skill, ctx, "how much did Apify make last month?") == NOT_FINAL
    assert client.calls == ["2026-10"]  # answered from the cache


async def test_check_raises_when_apify_is_down_even_with_an_old_value(tmp_path):
    client = fake(last=1240)
    skill, ctx = make(tmp_path, client)
    await skill.check("2026-10")
    client.error = ap.EarningsUnavailable("down")
    skill.clock = lambda: NOW + dt.timedelta(days=1)
    with pytest.raises(ap.EarningsUnavailable):
        await skill.check("2026-10")
