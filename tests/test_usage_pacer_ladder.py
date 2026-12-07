"""The usage pacer's step-up ladder (#2289, PR 2a): thresholds, one step per check, spacing, DILSHAN's 9-5, guards."""

from __future__ import annotations

import importlib.util
import pathlib
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

OFFICE = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "office-pc"
spec = importlib.util.spec_from_file_location("usage_pacer_ladder", OFFICE / "usage_pacer_ladder.py")
ladder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ladder)

MEL = ZoneInfo("Australia/Melbourne")
SAT = datetime(2026, 12, 5, 12, 0, tzinfo=MEL)  # Saturday noon: DILSHAN may go full


def at(step: int, when: datetime = SAT, ago: timedelta = timedelta(hours=1)) -> dict:
    return {"step": step, "changed_at": (when - ago).timestamp()}


@pytest.mark.parametrize("gap, want", [(-3.0, 0), (-3.01, 1), (-6.0, 1), (-6.01, 2), (-10.0, 2), (-10.01, 3),
                                       (-40, 3), (0.0, 0), (5.0, 0)])
def test_each_threshold_asks_for_its_step(gap, want):
    assert ladder.wanted(gap) == want


def test_it_climbs_one_step_per_check_even_when_far_behind():
    state, now, seen = None, SAT, []
    for _ in range(4):
        state, held = ladder.next_step(state, -15.0, True, now, [])
        seen.append(state["step"])
        now += timedelta(minutes=10)
    assert seen == [1, 2, 3, 3] and held == ""


def test_no_second_change_within_ten_minutes():
    state, _ = ladder.next_step(at(1), -8.0, True, SAT, [])
    assert state == {"step": 2, "changed_at": SAT.timestamp()}
    same, _ = ladder.next_step(state, -8.0, True, SAT + timedelta(minutes=9, seconds=59), [])
    assert same["step"] == 2  # 6+ behind would not climb anyway; spacing also holds a step down
    down, _ = ladder.next_step(state, 0.0, True, SAT + timedelta(minutes=9, seconds=59), [])
    assert down["step"] == 2
    down, _ = ladder.next_step(state, 0.0, True, SAT + timedelta(minutes=10), [])
    assert down == {"step": 1, "changed_at": (SAT + timedelta(minutes=10)).timestamp()}


def test_it_steps_down_one_step_only_once_less_than_two_behind():
    assert ladder.next_step(at(3), -2.0, True, SAT, [])[0]["step"] == 3  # 2 behind: hold
    assert ladder.next_step(at(3), -1.9, True, SAT, [])[0]["step"] == 2
    assert ladder.next_step(at(1), 4.0, True, SAT, [])[0]["step"] == 0
    assert ladder.next_step(at(2), -4.0, True, SAT, [])[0]["step"] == 2  # between: keep, never drop to the gap's step


def test_an_unchanged_step_keeps_its_changed_time():
    state, _ = ladder.next_step(at(2), -7.0, True, SAT, [])
    assert state == at(2)


@pytest.mark.parametrize("on, gap", [(False, -20.0), (True, None)])
def test_the_pacer_off_forces_step_zero_at_once(on, gap):
    state, held = ladder.next_step(at(3, ago=timedelta(minutes=1)), gap, on, SAT, ["disk watch"])
    assert state == {"step": 0, "changed_at": SAT.timestamp()} and held == ""


@pytest.mark.parametrize("hour, minute, light", [(8, 59, False), (9, 0, True), (16, 59, True), (17, 0, False)])
def test_dilshan_stays_light_on_weekdays_from_9_to_5(hour, minute, light):
    monday = datetime(2026, 12, 7, hour, minute, tzinfo=MEL)
    assert ladder.dilshan_light(monday) is light
    state, _ = ladder.next_step(at(2, monday), -12.0, True, monday, [])
    assert state["step"] == (2 if light else 3)


def test_saturday_and_sunday_have_no_light_hours():
    for day in (5, 6):
        noon = datetime(2026, 12, day, 12, 0, tzinfo=MEL)
        assert not ladder.dilshan_light(noon)
        assert ladder.next_step(at(2, noon), -12.0, True, noon, [])[0]["step"] == 3


def test_at_9am_on_a_weekday_step_3_drops_to_2_at_once_whatever_the_gap():
    nine = datetime(2026, 12, 7, 9, 0, tzinfo=MEL)
    state, _ = ladder.next_step(at(3, nine, timedelta(minutes=1)), -30.0, True, nine, [])
    assert state == {"step": 2, "changed_at": nine.timestamp()}


@pytest.mark.parametrize("guard", ["burn guard", "office-paused", "disk watch", "battery guard", "PRIVATE in use",
                                   "memory"])
def test_a_guard_holds_a_step_up_and_is_named(guard):
    state, held = ladder.next_step(at(1), -8.0, True, SAT, [guard])
    assert state == at(1) and held == guard


def test_a_guard_never_holds_a_step_down():
    state, held = ladder.next_step(at(2), 1.0, True, SAT, ["disk watch"])
    assert state["step"] == 1 and held == ""


def test_a_guard_is_named_even_inside_the_ten_minutes():
    _, held = ladder.next_step(at(1, ago=timedelta(minutes=2)), -8.0, True, SAT, ["battery guard"])
    assert held == "battery guard"


@pytest.mark.parametrize("saved", [None, "x", {"step": 9}, {"step": True}, {"step": -1}, {"step": "2"}])
def test_an_odd_saved_state_starts_from_step_zero(saved):
    assert ladder.next_step(saved, -40.0, True, SAT, [])[0] == {"step": 1, "changed_at": SAT.timestamp()}


def test_an_odd_change_time_does_not_freeze_the_ladder():
    assert ladder.next_step({"step": 1, "changed_at": "soon"}, 0.0, True, SAT, [])[0]["step"] == 0
