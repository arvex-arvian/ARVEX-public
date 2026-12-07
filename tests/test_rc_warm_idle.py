"""The idle refresh's pure rules (#1835): the timing log, the open-turn guard, decide, the parked beat, the alarm and
the spoken answer. A parked session still shows Running, so "running" alone isn't "answering"."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from arvex.watch.office_checks import UNKNOWN, Problem
from arvex.watch.rc_warm import (
    BACKOFF,
    IDLE_AFTER,
    OPEN_TURN_MAX,
    RC_IDS,
    Beat,
    Turns,
    beat_dict,
    decide,
    idle_after,
    idle_since,
    next_beat,
    parse_beat,
    rc_results,
    rc_text,
    read_turns,
    say_one,
    turn_open,
)

NOW = datetime(2026, 11, 19, 7, 0, tzinfo=timezone.utc)


def ago(minutes):
    return NOW - timedelta(minutes=minutes)


def stamp(minutes):
    return ago(minutes).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def beat(status="alive", fails=0, since=120, tried=None):
    return Beat("PRIVATE", NOW, status, fails, ago(since), None if tried is None else ago(tried))


# -- the timing log

def test_the_newest_times_for_this_laptop_only_are_read():
    log = "\n".join([
        f"rc_timing laptop=PRIVATE accepted_at={stamp(50)}", f"rc_timing laptop=PRIVATE done_at={stamp(48)}",
        f"rc_timing laptop=PRIVATE accepted_at={stamp(45)}", f"rc_timing laptop=PRIVATE done_at={stamp(44)}",
        f"rc_timing laptop=DILSHAN done_at={stamp(1)}",  # the other laptop
        f"rc_restart laptop=PRIVATE at={ago(60):%Y-%m-%dT%H:%M:%SZ} took_s=3.0",
        f"rc_restart laptop=PRIVATE at={ago(2):%Y-%m-%dT%H:%M:%SZ} result=failed",  # didn't come up: not activity
        f"rc_timing laptop=PRIVATE done_at={stamp(-30)}",  # a clock that jumped ahead
        "rc_timing laptop=PRIVATE done_at=yesterday", "garbage", "ted_at=2026",
    ])
    assert read_turns(log, "PRIVATE", NOW) == Turns(ago(45), ago(44), ago(60))
    assert read_turns("", "PRIVATE", NOW) == Turns()


def test_a_reply_being_written_is_an_open_turn():
    assert turn_open(Turns(accepted=ago(50)), NOW)  # taken, never finished
    assert turn_open(Turns(accepted=ago(50), done=ago(60)), NOW)
    assert not turn_open(Turns(accepted=ago(50), done=ago(49)), NOW)
    assert not turn_open(Turns(accepted=ago(50), restarted=ago(49)), NOW)  # the session restarted under it
    assert not turn_open(Turns(), NOW)


def test_an_interrupted_turn_counts_as_closed_after_three_hours():
    minutes = OPEN_TURN_MAX.total_seconds() / 60
    assert turn_open(Turns(accepted=ago(minutes - 1)), NOW)
    assert not turn_open(Turns(accepted=ago(minutes)), NOW)


def test_idle_since_is_the_newest_activity_and_none_without_evidence():
    assert idle_since(Turns(ago(50), ago(49), ago(90)), NOW) == ago(49)
    assert idle_since(Turns(ago(90), ago(89), ago(41)), NOW) == ago(41)
    assert idle_since(Turns(accepted=ago(50)), NOW) is None  # open turn: never refreshed
    assert idle_since(Turns(), NOW) is None  # nothing logged: never refreshed
    assert idle_since(Turns(restarted=ago(300)), NOW) is None  # no hook line: they may not fire, a reply may run


def test_the_beat_remembers_a_good_start_the_log_lost():
    turns = Turns(done=ago(90))
    assert idle_since(turns, NOW, beat("alive", since=10)) == ago(10)
    assert idle_since(turns, NOW, beat("restarted", tried=5)) == ago(5)
    assert idle_since(turns, NOW, beat("parked", 1, tried=1)) == ago(90)  # a failed refresh is not activity


# -- decide

def test_a_running_session_idle_too_long_is_refreshed():
    assert decide(True, beat(), NOW, True, ago(40)) == "refresh"
    assert decide(True, beat(), NOW, True, ago(39)) == "alive"
    assert decide(True, beat(), NOW, True, None) == "alive"  # open turn or no evidence
    assert decide(True, beat(), NOW, True, ago(31), timedelta(minutes=30)) == "refresh"


def test_off_never_refreshes():
    assert decide(True, beat(), NOW, False, ago(600)) == "off"
    assert decide(False, beat(), NOW, False, ago(600)) == "off"


def test_two_failed_refreshes_back_off_for_ten_minutes():
    assert decide(True, beat("parked", 1, tried=1), NOW, True, ago(60)) == "refresh"
    assert decide(True, beat("parked", 2, tried=1), NOW, True, ago(60)) == "hold"
    assert decide(True, beat("parked", 2, tried=BACKOFF.total_seconds() / 60), NOW, True, ago(60)) == "refresh"
    assert decide(True, beat("parked", 2, tried=1), NOW, True, ago(5)) == "alive"  # it answered: back to normal
    assert decide(False, beat("parked", 1, tried=1), NOW, True, None) == "start"  # /End worked, /Run didn't


def test_a_refresh_that_comes_back_is_restarted_then_alive():
    up = next_beat("PRIVATE", beat(), NOW, "refresh", came_up=True, answered=ago(45))
    assert (up.status, up.fails, up.tried, up.answered_at) == ("restarted", 0, NOW, ago(45))
    alive = next_beat("PRIVATE", up, NOW + timedelta(minutes=1), "alive", answered=ago(45))
    assert (alive.status, alive.fails, alive.tried) == ("alive", 0, None)


def test_a_failed_refresh_is_parked_and_counts_on():
    first = next_beat("PRIVATE", beat(), NOW, "refresh", came_up=False)
    assert (first.status, first.fails, first.since, first.tried) == ("parked", 1, NOW, NOW)
    t1 = NOW + timedelta(minutes=1)
    second = next_beat("PRIVATE", first, t1, "refresh", came_up=False)
    assert (second.status, second.fails, second.since, second.tried) == ("parked", 2, NOW, t1)
    held = next_beat("PRIVATE", second, t1 + timedelta(minutes=1), "hold")
    assert (held.status, held.fails, held.tried) == ("parked", 2, t1)
    gone = next_beat("PRIVATE", held, t1 + timedelta(minutes=2), "start", came_up=False)
    assert (gone.status, gone.fails, gone.since) == ("failed", 3, NOW)  # the same drop


@pytest.mark.parametrize("action", ["refresh", "start"])  # start: /End worked earlier, /Run didn't
def test_a_parked_session_that_comes_back_is_not_told_as_couldnt_be_restarted(action):
    up = next_beat("PRIVATE", beat("parked", 2, tried=11), NOW, action, came_up=True)
    assert (up.status, up.fails, up.tried) == ("restarted", 0, NOW)
    assert rc_results(up, NOW, True) == {"rc_failed:PRIVATE": None, "rc_stale:PRIVATE": None,
                                          "rc_parked:PRIVATE": None}
    assert "couldn't" not in say_one("PRIVATE", up, NOW)
    again = next_beat("PRIVATE", up, NOW + timedelta(minutes=1), "start", came_up=False)
    assert (again.status, again.fails) == ("failed", 2)  # it came up and died: those count as start fails


# -- the beat

def test_a_v2_beat_round_trips_with_parked_and_answered_at():
    b = Beat("PRIVATE", NOW, "parked", 2, ago(3), ago(1), ago(45))
    assert parse_beat(json.loads(json.dumps(beat_dict(b)))) == b
    assert beat_dict(b)["v"] == 2 and beat_dict(b)["answered_at"] == "2026-11-19T06:15:00Z"


def test_a_v1_beat_from_a_laptop_not_updated_yet_still_parses():
    v1 = {k: v for k, v in beat_dict(beat("failed", 1, tried=1)).items() if k != "answered_at"}
    assert parse_beat({**v1, "v": 1}) == beat("failed", 1, tried=1)
    assert parse_beat({**v1, "v": 1, "status": "parked"}) is None  # v1 never had it
    assert parse_beat({**v1, "v": 1.0}) is None and parse_beat({**v1, "v": True}) is None


def test_the_idle_setting_is_kept_in_range():
    assert idle_after("") == idle_after(None) == idle_after("soon") == IDLE_AFTER
    assert idle_after(" 30 ") == timedelta(minutes=30)
    assert (idle_after("1"), idle_after("999")) == (timedelta(minutes=15), timedelta(minutes=120))


# -- the alarm and the answer

def test_two_failed_refreshes_are_one_not_urgent_rc_parked():
    assert rc_results(beat("parked", 1), NOW, True)["rc_parked:PRIVATE"] is None
    results = rc_results(beat("parked", 2), NOW, True)
    assert results["rc_parked:PRIVATE"] == Problem("rc_parked:PRIVATE", False, 2)
    assert results["rc_failed:PRIVATE"] is None  # running but stuck is not "gone"
    assert rc_results(beat("failed", 2), NOW, True)["rc_parked:PRIVATE"] is None
    old = Beat("PRIVATE", ago(6), "parked", 2, ago(10))
    assert rc_results(old, NOW, True)["rc_parked:PRIVATE"] is UNKNOWN


def test_the_parked_push_and_its_back_to_normal_name_a_laptop_only():
    assert "rc_parked:PRIVATE" in RC_IDS and "rc_parked:OTHER" not in RC_IDS
    text = rc_text([Problem("rc_parked:PRIVATE", False, 2)], ["rc_parked:DILSHAN"])
    assert "PRIVATE's Remote Control session is idle and couldn't be refreshed (2 tries)" in text
    assert "Back to normal: DILSHAN's Remote Control session isn't stuck idle any more." in text


@pytest.mark.parametrize("fails,said", [
    (1, "PRIVATE is not answering, refreshing."),
    (2, "PRIVATE is not answering and couldn't be refreshed. The office alarm pushes you about it."),
])
def test_a_parked_laptop_is_not_answering(fails, said):
    assert say_one("PRIVATE", beat("parked", fails), NOW) == said
