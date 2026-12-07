"""Hands-free on the phone (#1970): the real phone page in node (tests/phone_handsfree_harness.js) with a fake mic,
socket, audio and Screen Wake Lock, and a clock that moves with each 100 ms block of sound. No phone or browser."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from arvex.phone import PHONE_WEB_DIR

from .web_files import phone_parts

WAKE, FOLLOW = "/api/voice?listen=wake", "/api/voice?listen=follow"


def run(scenario: str) -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    harness = Path(__file__).with_name("phone_handsfree_harness.js")
    done = subprocess.run([node, str(harness), str(PHONE_WEB_DIR / "events.js"), *map(str, phone_parts()), scenario],
                          capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_after_a_reply_the_next_sentence_needs_no_wake_word_until_the_window_ends():
    out = run("follow")
    urls = [url for url, _ in out["voice"]]
    # "ARVEX, what's the time?", "and tomorrow?" in the window, then 3 s of quiet (window 2 s, from the PC's
    # state): wake-only again, and after that reply a follow-up once more
    assert urls == [WAKE, FOLLOW, WAKE, FOLLOW]
    assert out["errors"] == [""]  # a follow-up clip with no words says nothing ("didn't catch that" is for Talk)
    modes = out["modes"]
    assert modes[0] == "suspended"  # a ring until the mic opened
    assert "wake" in modes and modes.index("wake") < modes.index("follow")  # "say ARVEX", then "just talk"
    assert "busy" in modes[modes.index("wake"):]  # the dot goes while ARVEX thinks and speaks


def test_each_turn_logs_its_time_from_the_end_of_speech_to_the_first_word_as_numbers_only():
    out = run("follow")
    turns = [e for e in out["events"] if e[0] == "voice_latency"]
    assert len(turns) == 3  # the three requests with words; the empty one plays nothing
    for _, reason, total, reply in turns:
        assert reason is None
        assert reply >= 400  # the fake PC takes 400 ms to answer
        assert total >= reply + 700  # the quiet that ended the sentence counts too


def test_the_mic_hears_nothing_while_arvex_thinks_or_speaks_nor_just_after():
    out = run("echo")
    # 4 s of loud sound while thinking and speaking, then 300 ms of ARVEX's voice dying away: only the request
    assert [url for url, _ in out["voice"]] == [WAKE]


def test_the_end_of_speech_follows_the_room_and_a_fan_never_runs_to_the_15_s_cap():
    out = run("noisy")
    (_, quiet_at), (_, fan_at), (_, over_fan_at) = out["voice"]
    fan = out["marks"]["fan"]
    # a sound that never pauses (the fan coming on) ends at about 4.7 s, not 15 s
    assert fan_at - fan <= 5500
    # and a sentence said over the fan is still heard and ends 0.7 s after it does
    assert over_fan_at > fan + 20000


def test_a_long_sentence_with_breaths_is_not_cut_in_two_when_the_room_is_learnt_again():
    out = run("long")
    assert [url for url, _ in out["voice"]] == [WAKE]  # one clip, sent once the talking stopped


def test_eight_seconds_of_fluent_speech_is_one_clip_and_leaves_the_room_level_as_it_was():
    out = run("fluent")
    # the dips between words stay at speech level: not taken for a fan, so not cut at about 4.7 s; and its levels
    # didn't become the room, so a normal-volume follow-up right after the reply is heard
    assert [url for url, _ in out["voice"]] == [WAKE, FOLLOW]
    assert out["voice"][0][1] >= out["marks"]["end"]


def test_a_cough_in_the_follow_up_window_keeps_the_rest_of_it():
    out = run("cough")
    assert [url for url, _ in out["voice"]] == [WAKE, FOLLOW, FOLLOW]


def test_a_reply_that_played_while_the_page_was_hidden_opens_no_follow_up_on_return():
    out = run("hidden")
    assert [url for url, _ in out["voice"]] == [WAKE, WAKE]


def test_the_time_is_taken_from_the_first_word_even_when_it_plays_before_the_answer():
    out = run("early")
    turns = [e for e in out["events"] if e[0] == "voice_latency"]
    assert len(turns) == 1
    _, _, total, reply = turns[0]
    assert reply >= 400
    assert 700 <= total < 2000  # not the reply's second sentence, 3 s later


def test_the_screen_is_kept_on_released_when_hidden_or_off_and_taken_again():
    out = run("lock")
    # on at load; hidden: let go; visible: again; switched off: let go; on: again. H held down, or pressed
    # in a list, changes nothing.
    assert out["lock"] == ["request", "release", "request", "release", "request"]
    assert out["saved"] == "on" and out["noteHidden"] is False
    assert out["note"] == "Works only while ARVEX is open on screen. Locking the phone or switching apps stops the mic."
    assert not [e for e in out["events"] if e[0] == "wake_lock_failed"]


def test_a_refused_screen_lock_says_set_auto_lock_and_is_logged_once_by_name():
    out = run("lock-refused")
    assert out["note"] == "Set Auto-Lock to Never while using hands-free." and out["warn"] is True
    assert [e for e in out["events"] if e[0] == "wake_lock_failed"] == [["wake_lock_failed", "NotAllowedError", None,
                                                                         None]]
    assert "release" not in out["lock"]


def test_hands_free_switched_by_voice_moves_the_chip_the_mic_and_the_screen_lock():
    out = run("voice")
    assert out["marks"]["chip"] == "Hands-free off"
    assert [url for url, _ in out["voice"]] == [WAKE]  # only the sentence said once it was on again
    assert out["lock"] == ["request", "release", "request"]
    assert out["saved"] == "on" and out["noteHidden"] is False


def test_switched_off_on_this_phone_the_mic_never_opens_and_the_dot_is_hidden():
    out = run("off")
    assert out["mics"] == 0 and out["voice"] == []
    assert out["lock"] == [] and out["modes"] == ["off"] and out["noteHidden"] is True
