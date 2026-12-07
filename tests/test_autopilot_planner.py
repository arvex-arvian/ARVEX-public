"""The autopilot's daily planner (#977): plain rules, saved per day, read out in one line."""

import json
from datetime import date, datetime, time

import pytest

from arvex.autopilot.planner import (
    BUSY_OKS,
    MAX_SHORTS_TODAY,
    BadPlan,
    load_plan,
    make_plan,
    plan_at,
    plan_from,
    plan_line,
    save_plan,
)

DAY = date(2026, 10, 28)
NOW = datetime(2026, 10, 28, 8, 0)
JOBS = ["gig_check", "email_check", "sales_check", "short"]


def test_a_calm_day_runs_everything():
    plan = make_plan(DAY, waiting_oks=2)
    assert plan.skip == {} and all(plan.allows(k) for k in JOBS)


def test_too_many_waiting_oks_hold_back_new_work_only():
    plan = make_plan(DAY, waiting_oks=BUSY_OKS + 1, shorts=2)
    assert not plan.allows("short") and not plan.allows("niche_scan")
    assert plan.allows("email_check") and plan.allows("sales_check") and plan.shorts == 0
    assert "Clear the 6 things" in plan.note


def test_dilshans_skips_and_extra_shorts_are_kept_and_capped():
    plan = make_plan(DAY, 0, {"short": "you said skip it today"}, shorts=9)
    assert not plan.allows("short") and plan.shorts == MAX_SHORTS_TODAY


def test_saved_per_day_and_a_broken_or_old_file_is_ignored(tmp_path):
    save_plan(tmp_path, make_plan(DAY, 0, {"gig_check": "x"}))
    assert load_plan(tmp_path, DAY).skip == {"gig_check": "x"}
    assert load_plan(tmp_path, date(2026, 10, 29)) is None
    (tmp_path / "2026-10-29.json").write_text("{nope", encoding="utf-8")
    assert load_plan(tmp_path, date(2026, 10, 29)) is None


GOOD = {"day": "2026-10-28", "skip": {"short": "you said skip it"}, "shorts": 1, "note": ""}


@pytest.mark.parametrize("change, field", [
    ({"day": 20261028}, "'day'"), ({"day": "today"}, "'day'"), ({"skip": ["short"]}, "'skip'"),
    ({"skip": {"short": 1}}, "'skip'"), ({"shorts": "2"}, "'shorts'"), ({"shorts": True}, "'shorts'"),
    ({"shorts": 99}, "'shorts'"), ({"shorts": -1}, "'shorts'"), ({"note": None}, "'note'"),
])
def test_a_plan_file_field_of_the_wrong_type_is_rejected_with_a_clear_line(tmp_path, caplog, change, field):
    with pytest.raises(BadPlan, match=field):
        plan_from({**GOOD, **change})
    (tmp_path / "2026-10-28.json").write_text(json.dumps({**GOOD, **change}), encoding="utf-8")
    assert load_plan(tmp_path, DAY) is None
    assert f"2026-10-28.json has a bad field: {field}" in caplog.text


def test_a_good_plan_file_reads_back_and_unknown_fields_are_ignored(tmp_path):
    assert plan_from({**GOOD, "later": 1}).skip == {"short": "you said skip it"}
    assert plan_from({"day": "2026-10-28"}).shorts == 0
    (tmp_path / "2026-10-28.json").write_text("[1, 2]", encoding="utf-8")
    assert load_plan(tmp_path, DAY) is None


def test_plan_time_setting():
    assert plan_at("") == time(7, 0) and plan_at("06:30") == time(6, 30) and plan_at("soon") == time(7, 0)


def test_plan_line():
    assert plan_line(None, JOBS, NOW, time(7, 0)).startswith("Today's plan isn't made yet; I make it at 7 AM.")
    plan = make_plan(DAY, 0, {"short": "you said skip it today"}, shorts=0)
    assert plan_line(plan, JOBS, NOW, time(7, 0)) == (
        "Today: the gig check, the email check, the sales check. No Short: you said skip it today.")
