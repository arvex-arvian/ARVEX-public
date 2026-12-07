"""The Apify skill on the real export reader (#1250): no injected client, files in tmp_path, and no network at all."""

import datetime as dt
import logging

import pytest

from arvex.autopilot.routine_job import NotBuiltYet
from arvex.shop import apify as ap
from arvex.shop import apify_http
from arvex.skills.apify import CANT_READ, NOT_CONNECTED
from tests.test_autopilot_jobs import Office
from tests.test_shop_apify import TOKEN
from tests.test_shop_apify_export import FIXTURE, HEADER, on, save
from tests.test_skill_apify import make, say

LAST = "how much did Apify make last month?"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """A token is set, yet any HttpApify or aiohttp session fails the test: nothing may call the guessed API_URL."""
    monkeypatch.setenv("APIFY_TOKEN", TOKEN)

    def refuse(*a, **k):
        raise AssertionError("the Apify skill opened the network")

    monkeypatch.setattr(ap, "HttpApify", refuse)
    monkeypatch.setattr(apify_http.aiohttp, "ClientSession", refuse)  # the client lives there since #2065


def export(tmp_path):
    return tmp_path / "earning" / "apify"


async def test_the_export_answers_last_month_with_no_client_given(tmp_path):
    save(export(tmp_path), "analytics.csv", FIXTURE.read_text(encoding="utf-8"))
    skill, ctx = make(tmp_path)
    assert isinstance(skill._client(), ap.ExportFile)
    assert skill._client().folder == export(tmp_path)
    assert await say(skill, ctx, LAST) == "Apify made about $811.65 last month, not final yet."
    assert await say(skill, ctx, "how much has Apify made so far this month?") == (
        "Apify made about $2.40 so far this month.")
    assert skill.cache.get("2026-10").earnings.net_cents == 81165


async def test_no_export_with_a_token_set_is_still_not_connected(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    skill, ctx = make(tmp_path)
    assert await say(skill, ctx, LAST) == NOT_CONNECTED
    export(tmp_path).mkdir(parents=True)  # an empty folder is no export either
    assert await say(skill, ctx, LAST) == NOT_CONNECTED
    assert TOKEN not in caplog.text


async def test_an_export_that_cannot_be_read_says_so_in_the_spec_words(tmp_path):
    save(export(tmp_path), "analytics.csv", "Date,Revenue (USD)\n2026-10-01,5\n")
    skill, ctx = make(tmp_path)
    assert CANT_READ == "I couldn't read the Apify export."
    assert await say(skill, ctx, LAST) == CANT_READ
    assert not skill.cache.path.exists()  # nothing guessed, nothing kept


async def test_a_missing_month_never_answers_zero_and_asks_for_a_newer_export(tmp_path):
    save(export(tmp_path), "analytics.csv", HEADER + "2026-09-01,5,0\n")
    skill, ctx = make(tmp_path)
    assert await say(skill, ctx, LAST) == "The Apify export has nothing for October yet; save a newer one."
    assert await say(skill, ctx, "how much did Apify make this month?") == (
        "The Apify export has nothing for November yet; save a newer one.")
    assert not skill.cache.path.exists()


async def test_a_part_month_export_is_not_spoken_as_final(tmp_path):
    save(export(tmp_path), "analytics.csv", HEADER + "2026-10-01,10,0\n", mtime=on(dt.date(2026, 10, 15)))
    skill, ctx = make(tmp_path, now=dt.datetime(2026, 11, 20, 9, 0))  # past the 14th
    assert await say(skill, ctx, LAST) == "Apify made about $8.00 last month, not final yet."


async def test_a_newly_saved_export_counts_at_once_not_after_an_hour(tmp_path):
    save(export(tmp_path), "a.csv", HEADER + "2026-10-01,10,0\n", mtime=1_000_000_000)
    skill, ctx = make(tmp_path)
    assert await say(skill, ctx, LAST) == "Apify made about $8.00 last month, not final yet."
    save(export(tmp_path), "b.csv", HEADER + "2026-10-01,20,0\n", mtime=2_000_000_000)  # same minute, same clock
    assert await say(skill, ctx, LAST) == "Apify made about $16.00 last month, not final yet."


async def test_a_broken_new_export_falls_back_to_the_last_value(tmp_path):
    save(export(tmp_path), "a.csv", HEADER + "2026-10-01,10,0\n", mtime=1_000_000_000)
    skill, ctx = make(tmp_path)
    await say(skill, ctx, LAST)
    save(export(tmp_path), "b.csv", "not an export", mtime=2_000_000_000)
    skill.clock = lambda: dt.datetime(2026, 11, 1, 12, 0)  # the cached value is over an hour old
    assert await say(skill, ctx, LAST) == (
        "I couldn't read the Apify export. Last I saw, it had made about $8.00 last month, not final yet.")
    with pytest.raises(ap.EarningsUnavailable):
        await skill.check("2026-10")  # the monthly check says it failed, rather than pass on an old value


async def test_a_deleted_export_says_where_to_save_one_not_an_old_value(tmp_path):
    path = save(export(tmp_path), "a.csv", HEADER + "2026-10-01,10,0\n")
    skill, ctx = make(tmp_path)
    await say(skill, ctx, LAST)
    path.unlink()
    skill.clock = lambda: dt.datetime(2026, 11, 1, 12, 0)
    assert await say(skill, ctx, LAST) == NOT_CONNECTED


# --- the autopilot's check on the 1st ---


async def test_the_monthly_check_with_no_export_is_quiet_not_failed(tmp_path):
    office = Office(tmp_path)
    with pytest.raises(NotBuiltYet, match="no Apify export saved yet"):
        await office.jobs.apify_check()
    assert not (tmp_path / "earning" / "apify.json").exists()


async def test_the_monthly_check_is_quiet_on_an_export_saved_before_the_month_ended(tmp_path):
    save(export(tmp_path), "analytics.csv", HEADER + "2026-10-01,10,0\n", mtime=on(dt.date(2026, 10, 20)))
    skill, ctx = make(tmp_path)  # 1 Nov, 9:30: the check's time
    with pytest.raises(ap.NotConnected):
        await skill.check("2026-10")
    assert not skill.cache.path.exists()  # two-thirds of October is not kept as October
    assert await say(skill, ctx, LAST) == "Apify made about $8.00 last month, not final yet."  # asked, it answers
    save(export(tmp_path / "office"), "analytics.csv", FIXTURE.read_text(encoding="utf-8"),
         mtime=on(dt.date(2026, 9, 29)))
    office = Office(tmp_path / "office")  # 27 Oct: September, from an export saved on 29 Sep
    with pytest.raises(NotBuiltYet):
        await office.jobs.apify_check()
    assert not (tmp_path / "office" / "earning" / "apify.json").exists()


async def test_the_monthly_check_reads_the_export_and_names_no_amount(tmp_path):
    save(export(tmp_path), "analytics.csv", FIXTURE.read_text(encoding="utf-8"), mtime=on(dt.date(2026, 10, 27)))
    office = Office(tmp_path)  # NOW is 27 Oct 2026: last month is September, and the export was saved after it
    line = await office.jobs.apify_check()
    assert line == "September's first numbers are in; ask me how much Apify made last month"
    assert office.apify.cache.get("2026-09").earnings.net_cents == 150
