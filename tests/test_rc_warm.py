"""The Remote Control keep-warm's pure rules (#1121): the beat, the restart rule, the alarm's checks, the answer."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from arvex.watch.office_checks import UNKNOWN, Problem
from arvex.watch.rc_warm import (
    BACKOFF,
    MAX_BEAT_BYTES,
    RC_IDS,
    Beat,
    BeatInbox,
    beat_dict,
    decide,
    keepwarm_on,
    next_beat,
    parse_beat,
    rc_results,
    rc_text,
    read_beat,
    read_beats,
    save_beat,
    save_setting,
    say_one,
    say_ready,
)

NOW = datetime(2026, 11, 9, 1, 0, tzinfo=timezone.utc)


def ago(minutes):
    return NOW - timedelta(minutes=minutes)


def beat(status="alive", fails=0, at=0, since=30, tried=None, laptop="PRIVATE"):
    return Beat(laptop, ago(at), status, fails, ago(since), None if tried is None else ago(tried))


# -- the heartbeat

def test_a_beat_round_trips_and_holds_only_its_fields(tmp_path):
    b = beat("failed", 2, tried=3)
    save_beat(tmp_path / "b.json", b)
    assert read_beat(tmp_path / "b.json") == b
    assert set(json.loads((tmp_path / "b.json").read_text())) == {"v", "laptop", "at", "status", "fails", "since",
                                                                   "tried", "answered_at"}


@pytest.mark.parametrize("change", [
    {"laptop": "STRANGER"}, {"status": "great"}, {"fails": -1}, {"fails": True}, {"fails": "2"}, {"at": "yesterday"},
    {"since": None}, {"tried": "soon"}, {"v": 3}, {"v": True}, {"v": 1}, {"token": "x"}, {"answered_at": "soon"},
])
def test_a_beat_with_a_wrong_or_extra_field_is_refused(change):
    assert parse_beat({**beat_dict(beat()), **change}) is None


def test_a_missing_or_broken_file_is_no_beat(tmp_path):
    assert read_beat(tmp_path / "none.json") is None
    (tmp_path / "bad.json").write_text("{half")
    assert read_beat(tmp_path / "bad.json") is None
    assert read_beats(tmp_path / "bad.json") == {}


def test_beats_under_the_wrong_name_are_left_out(tmp_path):
    path = tmp_path / "beats.json"
    path.write_text(json.dumps({"v": 1, "beats": {"DILSHAN": beat_dict(beat()), "PRIVATE": beat_dict(beat())}}))
    assert list(read_beats(path)) == ["PRIVATE"]


# -- the switch

def test_the_env_off_beats_the_voice_switch_which_beats_the_default(tmp_path):
    path = tmp_path / "s.json"
    assert keepwarm_on("", path) is True  # never set: on
    save_setting(path, False)
    assert keepwarm_on("", path) is False
    save_setting(path, True)
    assert keepwarm_on(" OFF ", path) is False
    assert keepwarm_on("on", path) is True


# -- the restart rule

def test_a_running_session_is_alive_and_a_gone_one_is_started():
    assert decide(True, None, NOW, True) == "alive"
    assert decide(False, None, NOW, True) == "start"
    assert decide(False, beat("failed", 1, tried=1), NOW, True) == "start"  # one fail: try again next minute


def test_off_starts_nothing_even_when_gone():
    assert decide(False, beat("failed", 5, tried=1), NOW, False) == "off"


def test_after_two_fails_it_backs_off_for_ten_minutes():
    assert decide(False, beat("failed", 2, tried=1), NOW, True) == "wait"
    assert decide(False, beat("failed", 2, tried=BACKOFF.total_seconds() / 60), NOW, True) == "start"
    assert decide(False, beat("failed", 2, tried=-1), NOW, True) == "start"  # a clock that went back can't block it


def test_fails_count_up_on_a_failed_start_and_reset_only_once_it_stays_up():
    first = next_beat("PRIVATE", beat("alive"), NOW, "start", came_up=False)
    assert (first.status, first.fails, first.since, first.tried) == ("failed", 1, NOW, NOW)
    second = next_beat("PRIVATE", first, NOW + timedelta(minutes=1), "start", came_up=False)
    assert (second.fails, second.since) == (2, NOW)  # the same drop: since stays when it was first seen gone
    waiting = next_beat("PRIVATE", second, NOW + timedelta(minutes=2), "wait")
    assert (waiting.status, waiting.fails, waiting.tried) == ("failed", 2, second.tried)
    back = next_beat("PRIVATE", waiting, NOW + timedelta(minutes=12), "start", came_up=True)
    assert (back.status, back.fails, back.since) == ("restarted", 2, NOW)  # not proven until the next run
    alive = next_beat("PRIVATE", back, NOW + timedelta(minutes=13), "alive")
    assert (alive.status, alive.fails, alive.tried) == ("alive", 0, None)


def test_a_restart_that_is_gone_again_at_the_next_run_counts_as_failed():
    first = next_beat("PRIVATE", beat("alive"), NOW, "start", came_up=True)
    assert (first.status, first.fails, first.tried) == ("restarted", 0, NOW)
    t1 = NOW + timedelta(minutes=1)
    assert decide(False, first, t1, True) == "start"
    second = next_beat("PRIVATE", first, t1, "start", came_up=True)  # the first one died: one fail
    assert (second.status, second.fails, second.since) == ("restarted", 1, NOW)
    t2 = NOW + timedelta(minutes=2)
    assert decide(False, second, t2, True) == "wait"  # the second one died too: back off
    waiting = next_beat("PRIVATE", second, t2, "wait")
    assert (waiting.status, waiting.fails, waiting.tried) == ("failed", 2, t1)
    assert rc_results(waiting, t2, True)["rc_failed:PRIVATE"] == Problem("rc_failed:PRIVATE", True, 2)
    assert say_one("PRIVATE", waiting, t2).startswith("PRIVATE couldn't be restarted.")


def test_a_failed_start_then_a_restart_that_dies_reaches_the_backoff():
    gone = next_beat("PRIVATE", beat("failed", 1, tried=1), NOW, "start", came_up=False)
    assert gone.fails == 2
    up = next_beat("PRIVATE", beat("failed", 1, tried=1), NOW, "start", came_up=True)
    assert (up.status, up.fails) == ("restarted", 1)
    assert decide(False, beat("restarted", 1, tried=1), NOW, True) == "wait"
    assert decide(True, beat("restarted", 1, tried=1), NOW, True) == "alive"


# -- the alarm

def test_alive_and_one_fail_are_fine_and_two_fails_are_urgent():
    assert rc_results(beat("alive"), NOW, True) == {"rc_failed:PRIVATE": None, "rc_stale:PRIVATE": None,
                                                    "rc_parked:PRIVATE": None}
    assert rc_results(beat("failed", 1), NOW, True)["rc_failed:PRIVATE"] is None
    told = rc_results(beat("failed", 2), NOW, True)["rc_failed:PRIVATE"]
    assert told == Problem("rc_failed:PRIVATE", True, 2)
    # a backoff try that came up but isn't proven yet keeps the push until a run finds it running
    assert rc_results(beat("restarted", 2), NOW, True)["rc_failed:PRIVATE"] == Problem("rc_failed:PRIVATE", True, 2)
    assert rc_results(beat("restarted", 1), NOW, True)["rc_failed:PRIVATE"] is None


def test_an_old_beat_is_stale_and_says_nothing_about_failing():
    results = rc_results(beat("alive", at=6), NOW, True)
    assert results["rc_stale:PRIVATE"] == Problem("rc_stale:PRIVATE", False, 6)
    assert results["rc_failed:PRIVATE"] is UNKNOWN


def test_no_beat_tells_nothing_and_off_clears_both():
    assert rc_results(None, NOW, True) == {}
    assert rc_results(beat("failed", 9, at=60), NOW, False) == {"rc_failed:PRIVATE": None, "rc_stale:PRIVATE": None,
                                                                "rc_parked:PRIVATE": None}


def test_the_ids_and_the_push_name_a_laptop_only():
    assert "rc_failed:DILSHAN" in RC_IDS and "rc_stale:PRIVATE" in RC_IDS
    assert "rc_failed:OTHER" not in RC_IDS and "feed_stale" not in RC_IDS
    text = rc_text([Problem("rc_failed:PRIVATE", True, 2)], ["rc_stale:DILSHAN"])
    assert "PRIVATE's Remote Control session couldn't be restarted (2 tries)" in text
    assert "Back to normal: DILSHAN's keep-warm check is running again." in text


# -- the answer

def test_the_spoken_answer_for_each_state():
    assert say_one("DILSHAN", beat("alive", laptop="DILSHAN"), NOW) == "DILSHAN is ready."
    assert say_one("PRIVATE", beat("restarted", since=3), NOW) == "PRIVATE dropped 3 minutes ago, restarting."
    assert say_one("PRIVATE", beat("failed", 1, since=1), NOW) == "PRIVATE dropped 1 minute ago, restarting."
    assert say_one("PRIVATE", beat("failed", 2), NOW).startswith("PRIVATE couldn't be restarted.")
    assert say_one("PRIVATE", beat("off"), NOW) == "PRIVATE isn't being kept warm."


def test_a_missing_old_or_future_beat_is_cant_tell():
    assert say_one("PRIVATE", None, NOW) == "I can't tell if PRIVATE is ready."
    assert say_one("PRIVATE", beat(at=5), NOW) == "I can't tell if PRIVATE is ready."
    assert say_one("PRIVATE", beat(at=-10), NOW) == "I can't tell if PRIVATE is ready."


def test_both_laptops_in_one_answer():
    beats = {"DILSHAN": beat(laptop="DILSHAN"), "PRIVATE": beat("restarted", since=3)}
    assert say_ready(beats, NOW) == "DILSHAN is ready. PRIVATE dropped 3 minutes ago, restarting."


# -- the inbox

@pytest.fixture
def inbox(tmp_path):
    return BeatInbox.with_token(tmp_path / "beats.json", tmp_path / "switch.json", "s3cret-token")


def test_the_inbox_keeps_only_a_hash_and_checks_the_token(inbox):
    assert inbox.enabled and "s3cret-token" not in inbox.token_sha256
    assert inbox.token_ok("s3cret-token")
    assert not inbox.token_ok("wrong") and not inbox.token_ok(None) and not inbox.token_ok("")


def test_no_token_means_no_route(tmp_path):
    off = BeatInbox.with_token(tmp_path / "b", tmp_path / "s", "  ")
    assert not off.enabled and not off.token_ok("")


def test_the_inbox_takes_a_remote_beat_and_refuses_the_rest(inbox):
    good = json.dumps(beat_dict(beat())).encode()
    assert inbox.accept(good, NOW) == beat()
    assert inbox.accept(json.dumps(beat_dict(beat(laptop="DILSHAN"))).encode(), NOW) is None  # only PRIVATE posts
    assert inbox.accept(json.dumps(beat_dict(beat(at=-10))).encode(), NOW) is None  # from the future
    assert inbox.accept(b"\xff\xfe", NOW) is None
    assert inbox.accept(b"[]", NOW) is None
    assert inbox.accept(b" " * (MAX_BEAT_BYTES + 1), NOW) is None


def test_the_inbox_keeps_the_newest_beat_and_replies_with_the_switch(inbox):
    inbox.save(beat(at=2))
    inbox.save(beat())
    assert read_beats(inbox.beats_path) == {"PRIVATE": beat()}
    assert inbox.reply() == {"keepwarm": "on"}
    save_setting(inbox.setting_path, False)
    assert inbox.reply() == {"keepwarm": "off"}
