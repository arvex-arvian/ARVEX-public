"""#1665 part 2: PRIVATE's runner pause rides in its keep-warm beat, and DILSHAN keeps it. Fakes only."""

import json
import os
from datetime import datetime, timedelta, timezone

import pytest
from aiohttp.test_utils import TestClient, TestServer

from arvex.hub import UIHub
from arvex.phone import PhoneDevices, create_phone_app
from arvex.watch import runner_report
from arvex.watch.rc_warm import MAX_BEAT_BYTES, Beat, BeatInbox, beat_dict, read_beats
from arvex.watch.runner_report import parse_runner, planned_pauses, read_reports
from scripts.rc_beat_post import beat_body, runner_field

TOKEN = "sentinel-rc-token"
HEADERS = {"Host": "dilshan.example.ts.net", "Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"}


def now():
    return datetime.now(timezone.utc).replace(microsecond=0)


def iso(when):
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def body(runner=None):
    t = now()
    beat = beat_dict(Beat("PRIVATE", t, "alive", 0, t))
    return json.dumps(beat if runner is None else {**beat, "runner": runner})


def paused(reason="in use", state="paused", since=None):
    return {"state": state, "reason": reason, "since": iso(since or now() - timedelta(minutes=3))}


@pytest.fixture
def inbox(tmp_path):
    return BeatInbox.with_token(tmp_path / "rc_beats.json", tmp_path / "rc_keepwarm.json", TOKEN)


async def post(tmp_path, inbox, data):
    app = create_phone_app(UIHub(), PhoneDevices(tmp_path / "phones.json"), beats=inbox)
    async with TestClient(TestServer(app)) as client:
        reply = await client.post("/api/rc/beat", data=data, headers=HEADERS)
        return reply.status


async def test_a_beat_with_a_paused_runner_is_saved_with_its_report(tmp_path, inbox):
    assert await post(tmp_path, inbox, body(paused())) == 200
    assert list(read_beats(inbox.beats_path)) == ["PRIVATE"]
    report = read_reports(tmp_path / "runner_pauses.json")["PRIVATE"]
    assert (report["state"], report["reason"]) == ("paused", "in use")
    assert planned_pauses(tmp_path / "runner_pauses.json") == {"PRIVATE"}


async def test_a_beat_without_runner_is_still_taken_and_writes_no_report(tmp_path, inbox):
    assert await post(tmp_path, inbox, body()) == 200
    assert list(read_beats(inbox.beats_path)) == ["PRIVATE"]
    assert not (tmp_path / "runner_pauses.json").exists()


@pytest.mark.parametrize("bad", [
    {"state": "asleep", "reason": None, "since": iso(now())},  # unknown state
    {"state": "paused", "reason": "x" * 41, "since": iso(now())},  # a string over 40 characters
    paused(since=now() + timedelta(hours=1)),  # since in the future
    paused(reason="gaming"),  # unknown reason
    {"state": "running", "reason": "in use", "since": iso(now())},  # running has no reason
    {**paused(), "token": "x"},  # an extra field
    "paused",
])
async def test_a_bad_runner_value_is_dropped_and_the_beat_still_saved(tmp_path, inbox, bad):
    assert await post(tmp_path, inbox, body(paused())) == 200
    assert await post(tmp_path, inbox, body(bad)) == 200  # a new app each post: no 10 s gap
    assert list(read_beats(inbox.beats_path)) == ["PRIVATE"]
    assert read_reports(tmp_path / "runner_pauses.json") == {}  # the earlier pause no longer counts


def test_the_biggest_beat_with_a_runner_fits_the_route():
    t = now()
    beat = beat_dict(Beat("PRIVATE", t, "restarted", 99_999, t, t, t))
    assert len(beat_body(beat, t).decode()) < MAX_BEAT_BYTES  # no pause file: no field
    big = json.dumps({**beat, "runner": paused("low memory", "draining")})
    assert len(big.encode()) < MAX_BEAT_BYTES


def test_private_sends_its_pause_state_and_nothing_when_there_is_none(tmp_path):
    t = now()
    path = tmp_path / "private_pause_state.json"
    assert runner_field(t, path) is None  # the pause isn't installed
    since = (t - timedelta(minutes=2)).timestamp()
    path.write_text(json.dumps({"mode": "draining", "reason": "in use", "since": since, "pid": 4, "input_at": 1}))
    assert runner_field(t, path) == {"state": "draining", "reason": "in use", "since": iso(t - timedelta(minutes=2))}
    path.write_text(json.dumps({"mode": "running", "reason": "in use", "since": since}))
    assert runner_field(t, path)["reason"] is None  # a reason left from the last pause isn't sent while running
    sent = json.loads(beat_body({"v": 2}, t, path))
    assert set(sent) == {"v", "runner"}


@pytest.mark.parametrize("text", ["{", "[]", '{"mode": "paused", "reason": "in use", "since": 1e400}',
                                  '{"mode": "paused", "reason": "in use", "since": "soon"}',
                                  '{"mode": "paused", "reason": null, "since": 5}'])
def test_a_broken_pause_state_sends_no_runner_field(tmp_path, text):
    path = tmp_path / "private_pause_state.json"
    path.write_text(text)
    assert runner_field(now(), path) is None
    assert json.loads(beat_body({"v": 2}, now(), path)) == {"v": 2}


def test_a_pause_state_the_controller_stopped_updating_sends_no_runner_field(tmp_path):
    t = now()
    path = tmp_path / "private_pause_state.json"
    path.write_text(json.dumps({"mode": "paused", "reason": "in use", "since": (t - timedelta(hours=1)).timestamp()}))
    assert runner_field(t, path) is not None
    old = (t - timedelta(minutes=10)).timestamp()
    os.utime(path, (old, old))  # private_pause.py saves every minute: 10 minutes old means it stopped
    assert runner_field(t, path) is None
    assert json.loads(beat_body({"v": 2}, t, path)) == {"v": 2}


def test_a_report_counts_for_15_minutes_and_a_far_off_one_never(tmp_path):
    path, t = tmp_path / "runner_pauses.json", now()
    runner_report.save_report(path, "PRIVATE", parse_runner(paused(), t), t)
    assert planned_pauses(path, t + timedelta(minutes=14)) == {"PRIVATE"}
    assert planned_pauses(path, t + timedelta(minutes=16)) == set()
    runner_report.save_report(path, "PRIVATE", parse_runner(paused(state="running", reason=None), t), t)
    assert planned_pauses(path, t) == set()  # running is no pause
    path.write_text(json.dumps({"v": 1, "runners": {"PRIVATE": {**paused(), "until": iso(t + timedelta(days=9))}}}))
    assert planned_pauses(path, t) == set()
    path.write_text("{")
    assert planned_pauses(path, t) == set()
