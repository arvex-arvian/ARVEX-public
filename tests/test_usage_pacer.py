"""The weekly usage pacer's line and reading rules (#2289, PR 1): scripts/usage_pacer.py."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import usage_pacer as up  # noqa: E402

MEL = up.usage_plan.MELBOURNE
WED_ANCHOR = (datetime(2026, 12, 2, 0, 0, tzinfo=MEL), 18.0)  # Dilshan's 1 Dec 12pm numbers


def mel(*args: int) -> datetime:
    return datetime(*args, tzinfo=MEL)


def plan(at: datetime, pct: float = 30.0, source: str = "plan", reset: str | None = "2026-12-07T10:00+11:00") -> dict:
    return {"pct": pct, "source": source, "read_at": at.isoformat(timespec="minutes"), "reset_at": reset}


@pytest.mark.parametrize("day, want", [(3, 33), (4, 48), (5, 63), (6, 78), (7, 92)])
def test_the_anchored_line_meets_dilshans_end_of_day_targets(day, want):
    # end of Wed 2 Dec is Thu 3 Dec 00:00, and so on to the end of Sun 6 Dec
    assert abs(up.target_at(mel(2026, 12, day, 0, 0), WED_ANCHOR) - want) <= 1


def test_the_anchored_line_is_98_at_the_reset_and_starts_at_the_anchor():
    assert up.target_at(mel(2026, 12, 7, 9, 59, 59), WED_ANCHOR) == pytest.approx(98, abs=0.01)
    assert up.target_at(WED_ANCHOR[0], WED_ANCHOR) == 18
    rate = (up.target_at(mel(2026, 12, 4, 12, 0), WED_ANCHOR) - up.target_at(mel(2026, 12, 4, 11, 0), WED_ANCHOR))
    assert rate == pytest.approx(0.62, abs=0.02)  # about 0.63 points an hour


def test_before_the_anchor_the_line_runs_from_zero_at_the_reset_to_it():
    assert up.target_at(mel(2026, 11, 30, 10, 0), WED_ANCHOR) == 0
    assert 0 < up.target_at(mel(2026, 12, 1, 12, 0), WED_ANCHOR) < 18


def test_with_no_anchor_it_is_0_at_the_reset_49_halfway_and_98_a_week_later():
    start = mel(2026, 11, 30, 10, 0)
    assert up.target_at(start) == 0
    assert up.target_at(start + timedelta(days=3, hours=12)) == 49
    assert up.target_at(mel(2026, 12, 7, 9, 59, 59)) == pytest.approx(98, abs=0.01)
    assert up.target_at(mel(2026, 12, 7, 10, 0)) == 0  # the next week starts again


@pytest.mark.parametrize("start, hours", [(datetime(2027, 3, 28, 23, tzinfo=timezone.utc), 169),  # AEDT -> AEST
                                          (datetime(2026, 9, 28, 0, tzinfo=timezone.utc), 167)])  # AEST -> AEDT
def test_with_no_anchor_a_daylight_saving_week_is_still_a_straight_line(start, hours):
    assert start.astimezone(MEL).hour == 10 and start.astimezone(MEL).weekday() == 0
    assert up.next_reset(start) - start == timedelta(hours=hours)  # wall-clock Monday 10:00 to Monday 10:00
    assert up.target_at(start) == 0
    assert up.target_at(start + timedelta(hours=hours / 2)) == 49
    assert up.target_at(start + timedelta(hours=hours) - timedelta(seconds=1)) == pytest.approx(98, abs=0.01)


@pytest.mark.parametrize("data", [None, [], {}, {"anchor": 5}, {"anchor": {"at": "2026-12-02T00:00", "pct": 18}},
                                  {"anchor": {"at": "2026-12-02T00:00+11:00", "pct": "18"}},
                                  {"anchor": {"at": "2026-12-02T00:00+11:00", "pct": True}},
                                  {"anchor": {"at": "2026-12-02T00:00+11:00", "pct": 98}},
                                  {"anchor": {"at": "2026-12-02T00:00+11:00", "pct": 10 ** 400}},
                                  {"anchor": {"at": "2026-11-25T00:00+11:00", "pct": 18}},  # last week's
                                  {"anchor": {"at": "nope", "pct": 18}}])
def test_a_missing_malformed_or_old_anchor_is_ignored(data):
    assert up.anchor_of(data, mel(2026, 12, 3, 12, 0)) is None


def test_the_committed_anchor_is_wednesday_at_18_and_expires_with_its_week():
    data = json.loads((ROOT / up.ANCHOR_FILE).read_text(encoding="utf-8"))
    assert up.anchor_of(data, mel(2026, 12, 3, 12, 0)) == WED_ANCHOR
    assert up.anchor_of(data, mel(2026, 12, 7, 10, 0)) is None  # the next week starts from 0 again


def test_a_fresh_plan_or_screenshot_reading_turns_the_pacer_on():
    now = mel(2026, 12, 3, 12, 0)
    assert up.usable(plan(now - timedelta(hours=2)), now) == (True, "")  # 2 h old still counts
    assert up.usable(plan(now - timedelta(minutes=5), source="screenshot", reset=None), now) == (True, "")


@pytest.mark.parametrize("reading, note", [
    (None, "pacer off: no real reading this week"),
    (plan(mel(2026, 12, 3, 11, 50), source="estimate"), "pacer off: no real reading this week"),
    (plan(mel(2026, 12, 3, 9, 59)), "pacer off: no real reading since 03 Dec 09:59"),  # 2 h 1 min old
    (plan(mel(2026, 12, 3, 12, 5)), "pacer off: the real reading has no usable time or percent"),  # from the future
    ({"pct": "30", "source": "plan", "read_at": "2026-12-03T11:50+11:00"},
     "pacer off: the real reading has no usable time or percent"),
    (plan(mel(2026, 12, 3, 11, 50), reset="2026-12-03T11:55+11:00"), "pacer off: no real reading since the reset"),
])
def test_an_estimate_a_stale_or_an_odd_reading_turns_the_pacer_off_and_says_why(reading, note):
    on, why = up.usable(reading, mel(2026, 12, 3, 12, 0))
    assert not on and why.startswith(note)


def test_the_view_shows_reading_target_and_gap_with_behind_negative():
    now = mel(2026, 12, 4, 0, 0)  # end of Thu: target about 48
    v = up.view(now, plan(now - timedelta(minutes=20), pct=40.0), WED_ANCHOR)
    assert v["on"] and v["reading_pct"] == 40.0 and v["source"] == "plan" and v["step"] == 0
    assert v["gap"] == round(40.0 - v["target_pct"], 1) < -7
    assert v["reset_at"] == "2026-12-07T10:00+11:00" and v["end_pct"] == 98
    assert v["anchor"] == {"at": "2026-12-02T00:00+11:00", "pct": 18.0}
    line = up.log_line(v)
    assert line.startswith("usage pacer: reading 40.0 (plan 23:40) target 47.") and line.endswith("step 0")


def test_the_view_when_off_has_a_target_but_no_reading_or_gap():
    now = mel(2026, 12, 4, 0, 0)
    v = up.view(now, plan(now - timedelta(hours=3)), None)
    assert not v["on"] and v["reading_pct"] is None and v["gap"] is None and v["target_pct"] > 0
    assert v["source"] == "plan" and v["note"] == "pacer off: no real reading since 03 Dec 21:00"
    assert up.log_line(v) == f"usage pacer: {v['note']}; target {v['target_pct']:.1f} step 0"
    est = up.view(now, plan(now, source="estimate"), None)
    assert est["source"] is None and est["read_at"] is None  # an estimate is never shown as the pacer's reading
