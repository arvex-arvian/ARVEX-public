"""Usage breakdown (#966): the voice answer, the private /usage page, and the shares-only line. No mic or API key."""

from datetime import datetime, timedelta

import pytest
from aiohttp.test_utils import TestClient, TestServer

from arvex import usage
from arvex.hub import UIHub
from arvex.server import create_app
from arvex.skills import SkillContext
from arvex.skills.usage_report import SAID_UNREADABLE, UsageReportSkill, spoken, usage_command
from arvex.usage import API, FREE, MAX, UsageLedger, breakdown, period_start, public_shares, shares_line

NOW = datetime.now().astimezone()


async def filled(path, now=NOW):
    ledger = UsageLedger(path)
    for _ in range(6):
        await ledger.record(source=API, kind="chat", model="claude-sonnet-5-5", cost_usd=0.07, now=now)
    for _ in range(3):
        await ledger.record(source=MAX, kind="work", model="claude-code", cost_usd=0.3667, seconds=40, now=now)
    await ledger.record(source=FREE, kind="chat", model="free", now=now)
    return ledger


@pytest.mark.parametrize("text,period", [
    ("ARVEX, how much have you used today?", "today"), ("how much have you spent this week", "week"),
    ("how much did you spend this month", "month"), ("what did you cost today?", "today"),
    ("usage today", "today"), ("how much have you used", "today"), ("your usage this month", "month")])
def test_usage_phrases(text, period):
    assert usage_command(text) == period


@pytest.mark.parametrize("text", [
    "how much did the milk cost", "how much have you used the timer", "how much have I spent on Claude this month",
    "what's the usage of this word", "how much is left on the Max plan today", "usage of python"])
def test_other_questions_are_left_alone(text):
    assert usage_command(text) is None


async def test_the_spoken_answer_for_each_period(tmp_path):
    ledger = await filled(tmp_path / "u.jsonl")
    await ledger.record(source=API, kind="chat", model="m", cost_usd=5.0, now=NOW - timedelta(days=40))
    skill = UsageReportSkill(ledger)
    said = await skill.run(SkillContext(), "today")
    assert said == ("Today: about $0.42 on the API. 60% of jobs on the API, 30% on the Max plan and 10% on free "
                    "models. The Max plan saved about $1.10.")
    assert (await skill.run(SkillContext(), "month")).startswith("This month: about $0.42")


async def test_nothing_yet_no_max_saving_and_an_unreadable_ledger(tmp_path):
    empty = UsageReportSkill(UsageLedger(tmp_path / "none.jsonl"))
    assert await empty.run(SkillContext(), "week") == "Nothing used yet this week."
    only_api = UsageLedger(tmp_path / "api.jsonl")
    await only_api.record(source=API, kind="chat", model="m", cost_usd=0.1)
    assert spoken(only_api.summary(period_start("today")), "today") == \
        "Today: about $0.10 on the API. 100% of jobs on the API."
    (tmp_path / "bad.jsonl").write_text("not json\n{\"time\": 5}\n", encoding="utf-8")
    assert await UsageReportSkill(UsageLedger(tmp_path / "bad.jsonl")).run(SkillContext(), "today") == \
        "Nothing used yet today."

    class Broken:
        def summary(self, since):
            raise OSError("locked")

    assert await UsageReportSkill(Broken()).run(SkillContext(), "today") == SAID_UNREADABLE


async def test_public_shares_have_no_money_tokens_or_seconds(tmp_path, capsys, monkeypatch):
    ledger = await filled(tmp_path / "u.jsonl")
    shares = public_shares(ledger.summary(period_start("today")), "today")
    assert shares == {"period": "today", "shares": {"api": 60, "max": 30, "free": 10}}
    line = shares_line(shares)
    assert line == "Brain sources today: API 60% · Max 30% · Free 10%"
    for bad in ("$", "cost", "usd", "seconds", "0.42", "42", "1.10", "110"):
        assert bad not in line and bad not in str(shares), bad
    monkeypatch.setattr(usage, "ledger", ledger)
    assert usage.main(["--shares"]) == 0
    assert capsys.readouterr().out.strip() == line
    assert shares_line(public_shares(UsageLedger(tmp_path / "x").summary(NOW), "week")) == \
        "Brain sources this week: no calls yet"


async def test_the_page_and_its_json_only_answer_on_this_pc(tmp_path, monkeypatch):
    monkeypatch.setattr(usage, "ledger", await filled(tmp_path / "u.jsonl"))
    async with TestClient(TestServer(create_app(UIHub()))) as client:
        here = f"127.0.0.1:{client.server.port}"
        page = await client.get("/usage", headers={"Host": here})
        assert page.status == 200 and "What ARVEX" in await page.text()
        data = await (await client.get("/api/usage", headers={"Host": here})).json()
        assert data["today"]["api"] == {"calls": 6, "share": 60, "cost_usd": 0.42, "seconds": 0}
        assert set(data) == {"today", "week", "month"}
        for path in ("/usage", "/api/usage"):
            assert (await client.get(path, headers={"Host": "evil.example:8765"})).status == 403
            assert (await client.get(path, headers={"Host": here, "Origin": "http://evil.example"})).status == 403
            assert (await client.get(path, headers={"Host": here, "Origin": f"http://{here}"})).status == 200


def test_breakdown_counts_each_period(tmp_path):
    ledger = UsageLedger(tmp_path / "u.jsonl")
    assert breakdown(ledger)["month"]["free"] == {"calls": 0, "share": 0, "cost_usd": 0.0, "seconds": 0}
