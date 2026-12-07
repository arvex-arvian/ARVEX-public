"""The office's local check (#1378): settings file, bug watch feed, runners, restarts. Fake files in tmp_path, a fake
clock, a fake ntfy and a fake task starter. No real task is started and nothing goes over the network."""

import asyncio
import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import PureWindowsPath

import pytest

from arvex.notify import Urgency
from arvex.watch.local_checks import (
    LOCAL_IDS,
    RESTARTABLE,
    RETRY_RESTART_AFTER,
    RUNNER_UNSEEN_AFTER,
    SETTINGS_KEYS,
    LocalSnapshot,
    SettingsFacts,
    hold_paused_runners,
    local_text,
    restart_results,
    restarts_due,
    run_local_checks,
    tries_left,
)
from arvex.watch.office_checks import UNKNOWN, Problem
from arvex.watch.office_read import read_settings
from arvex.watch.self_checks import RunnerSeen
from scripts import office_alarm
from scripts.office_alarm import local_check, start_task

NOW = datetime(2026, 11, 6, 0, 0, tzinfo=timezone.utc)
SECRET = "sk-ant-SENTINEL-do-not-print"
GOOD = {"permissions": {"allow": [SECRET]}, "hooks": {"PreToolUse": []}, "env": {"KEY": SECRET}}


def iso(when):
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def ago(minutes):
    return NOW - timedelta(minutes=minutes)


def problems(results):
    return sorted(cid for cid, r in results.items() if isinstance(r, Problem))


def snap(**kw):
    base = dict(settings=SettingsFacts(True), feed_at=NOW, runners=(RunnerSeen("DILSHAN-2", NOW),
                                                                     RunnerSeen("DILSHAN-3", NOW)))
    return LocalSnapshot(**{**base, **kw})


# -- the settings file

def test_a_good_settings_file_is_fine(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(GOOD))
    assert read_settings(path) == SettingsFacts(True, ())


def test_a_stray_character_is_invalid_and_the_text_is_not_kept(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("x" + json.dumps(GOOD))  # the 6 Nov file: one stray letter
    facts = read_settings(path)
    assert facts == SettingsFacts(False) and SECRET not in repr(facts)


@pytest.mark.parametrize("text", ["[1, 2]", '"just a string"', "null", '{"permissions": {}', "\udcff"])
def test_anything_but_a_json_object_is_invalid(tmp_path, text):
    path = tmp_path / "settings.json"
    path.write_bytes(text.encode("utf-8", "surrogateescape"))
    assert read_settings(path) == SettingsFacts(False)


def test_a_missing_key_is_named(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"permissions": {}}))
    assert read_settings(path) == SettingsFacts(True, ("hooks",))


def test_a_notepad_byte_order_mark_is_allowed(tmp_path):
    path = tmp_path / "settings.json"
    path.write_bytes(b"\xef\xbb\xbf" + json.dumps(GOOD).encode())
    assert read_settings(path) == SettingsFacts(True, ())


def test_deep_nesting_is_invalid_not_a_crash(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("[" * 200_000 + "]" * 200_000)
    assert read_settings(path) == SettingsFacts(False)


@pytest.mark.parametrize("make", [
    lambda tmp: None,  # no path set
    lambda tmp: tmp / "nowhere" / "settings.json",  # missing
    lambda tmp: tmp,  # a folder
])
def test_a_settings_file_that_cant_be_read_is_unknown(tmp_path, make):
    assert read_settings(make(tmp_path)) is None


def test_a_huge_settings_file_is_unknown(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"permissions": "' + "a" * 2**20 + '", "hooks": {}}')
    assert read_settings(path) is None


def test_the_settings_file_is_only_read(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("x{}")
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    read_settings(path)
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before and os.listdir(tmp_path) == ["settings.json"]


def test_settings_results():
    assert problems(run_local_checks(snap(), NOW)) == []
    assert problems(run_local_checks(snap(settings=SettingsFacts(False)), NOW)) == ["settings_invalid"]
    results = run_local_checks(snap(settings=SettingsFacts(True, ("hooks",))), NOW)
    assert results["settings_keys"] == Problem("settings_keys", True, 2) and results["settings_invalid"] is None
    unread = run_local_checks(snap(settings=None), NOW)
    assert unread["settings_invalid"] is UNKNOWN and unread["settings_keys"] is UNKNOWN  # missing isn't "fine"


def test_the_push_names_the_key_or_the_problem_never_a_value():
    text = local_text([Problem("settings_invalid", True, 0)], [])
    assert "not valid JSON" in text
    text = local_text([Problem("settings_keys", True, 3)], [])
    assert text == "The office settings file is missing: permissions, hooks."
    assert local_text([], ["settings_invalid", "settings_keys"]) == (
        "Back to normal: the office settings file is valid again. "
        "Back to normal: the office settings file has all its sections.")


# -- the feed

@pytest.mark.parametrize("minutes, stale", [(4, False), (5, True), (600, True)])
def test_the_feed_is_stale_after_five_minutes(minutes, stale):
    results = run_local_checks(snap(feed_at=ago(minutes)), NOW)
    assert (results["feed_stale"] == Problem("feed_stale", False, minutes)) if stale else results["feed_stale"] is None


def test_a_missing_feed_is_unknown():
    assert run_local_checks(snap(feed_at=None), NOW)["feed_stale"] is UNKNOWN


# -- HQ's data age (#1441)

@pytest.mark.parametrize("minutes, stale", [(0, False), (19, False), (20, True), (27, True), (600, True)])
def test_hq_data_is_stale_from_twenty_minutes(minutes, stale):
    result = run_local_checks(snap(hq_at=ago(minutes)), NOW)["hq_stale"]
    assert result == Problem("hq_stale", False, minutes) if stale else result is None


def test_missing_hq_data_is_stale_not_unknown():
    assert run_local_checks(snap(hq_missing=True), NOW)["hq_stale"] == Problem("hq_stale", False, 0)


def test_hq_data_not_watched_is_no_problem():
    assert run_local_checks(snap(), NOW, ["hq_stale"])["hq_stale"] is None


def test_the_hq_push_uses_fixed_words():
    assert local_text([Problem("hq_stale", False, 27)], []) == (
        "HQ data is 27 minutes old: the dashboard refresh is late or stuck.")
    assert local_text([Problem("hq_stale", False, 0)], []) == (
        "HQ data is missing: the dashboard refresh hasn't written data.json.")
    assert local_text([], ["hq_stale"]) == "Back to normal: HQ data is fresh again."


# -- the runners

@pytest.mark.parametrize("minutes, told", [(9, False), (10, True), (720, True)])
def test_a_runner_is_a_problem_from_ten_minutes_unseen(minutes, told):
    s = snap(runners=(RunnerSeen("PRIVATE", ago(minutes)),))
    assert problems(run_local_checks(s, NOW)) == (["runner_unseen:PRIVATE"] if told else [])


def test_dilshan_3_is_watched_and_only_dilshan_is_retired():  # #1376
    s = snap(runners=(RunnerSeen("DILSHAN", ago(99999)), RunnerSeen("DILSHAN-3", ago(67)),
                      RunnerSeen("DILSHAN-2", ago(1))))
    results = run_local_checks(s, NOW)
    assert problems(results) == ["runner_unseen:DILSHAN-3"] and "runner_unseen:DILSHAN" not in results


@pytest.mark.parametrize("rows", [
    (RunnerSeen("DILSHAN-2", ago(500)), RunnerSeen("DILSHAN-2", ago(1))),
    (RunnerSeen("DILSHAN-2", ago(1)), RunnerSeen("DILSHAN-2", ago(500))),
    (RunnerSeen("DILSHAN-2", None), RunnerSeen("DILSHAN-2", ago(1))),
    (RunnerSeen("DILSHAN-2", ago(1)), RunnerSeen("DILSHAN-2", None)),
])
def test_an_old_row_with_the_same_name_does_not_decide(rows):  # the likely cause of the silent 6 Nov
    assert run_local_checks(snap(runners=rows), NOW)["runner_unseen:DILSHAN-2"] is None
    down = tuple(RunnerSeen(r.name, None if r.last_seen is None else r.last_seen - timedelta(hours=1)) for r in rows)
    assert isinstance(run_local_checks(snap(runners=down), NOW)["runner_unseen:DILSHAN-2"], Problem)


def test_a_runner_that_never_checked_in_is_unknown():
    assert run_local_checks(snap(runners=(RunnerSeen("NEW", None),)), NOW)["runner_unseen:NEW"] is UNKNOWN


def test_with_no_database_or_no_gitea_a_known_runner_stays_open_and_a_removed_one_clears():
    known = ["runner_unseen:PRIVATE"]
    assert run_local_checks(snap(runners=None), NOW, known)["runner_unseen:PRIVATE"] is UNKNOWN
    gone = snap(runners=(RunnerSeen("DILSHAN-2", ago(60)),), gitea_up=False)
    results = run_local_checks(gone, NOW, known)
    assert results["runner_unseen:PRIVATE"] is UNKNOWN and "runner_unseen:DILSHAN-2" not in results
    assert run_local_checks(snap(runners=()), NOW, known)["runner_unseen:PRIVATE"] is None


def test_the_ids_are_ones_the_saved_state_may_hold():
    for cid in ("settings_invalid", "settings_keys", "feed_stale", "hq_stale", "runner_unseen:DILSHAN-3",
                "restart_failed:feed",
                "restart_failed:DILSHAN-2"):
        assert cid in LOCAL_IDS
    for cid in ("restart_failed:PRIVATE", "restart_failed:", "runner_unseen:has space", "settings_keys:x"):
        assert cid not in LOCAL_IDS


# -- restarts, pure

def test_restarts_are_due_only_for_what_is_down_and_not_tried_in_half_an_hour():
    results = run_local_checks(snap(feed_at=ago(30), runners=(RunnerSeen("DILSHAN-2", ago(30)),
                                                              RunnerSeen("PRIVATE", ago(30)))), NOW)
    assert restarts_due(results, {}, NOW) == ["feed", "DILSHAN-2"]  # PRIVATE is on another PC: not in the list
    assert restarts_due(results, {"feed": ago(29)}, NOW) == ["DILSHAN-2"]
    assert restarts_due(results, {"feed": NOW - RETRY_RESTART_AFTER}, NOW) == ["feed", "DILSHAN-2"]
    assert restarts_due(run_local_checks(snap(feed_at=None), NOW), {}, NOW) == []  # unknown: nothing started


def test_restart_failed_when_the_start_fails_or_it_is_still_down_after_one():
    down = run_local_checks(snap(feed_at=ago(30)), NOW)
    assert restart_results(down, {}, {"feed": True})["restart_failed:feed"] is None  # wait for the next run
    assert restart_results(down, {}, {"feed": False})["restart_failed:feed"] == Problem("restart_failed:feed", True, 0)
    assert isinstance(restart_results(down, {"feed": ago(5)}, {})["restart_failed:feed"], Problem)
    assert restart_results(run_local_checks(snap(), NOW), {"feed": ago(5)}, {})["restart_failed:feed"] is None
    assert restart_results(run_local_checks(snap(feed_at=None), NOW), {"feed": ago(5)}, {})[
        "restart_failed:feed"] is UNKNOWN


def test_a_runner_keeps_its_start_while_up_and_the_feed_does_not():
    up = run_local_checks(snap(runners=(RunnerSeen("DILSHAN-3", ago(1)),)), NOW)
    assert tries_left(up, {"DILSHAN-3": ago(29), "feed": ago(29)}, NOW) == {"DILSHAN-3": ago(29)}
    assert tries_left(up, {"DILSHAN-3": ago(39)}, NOW) == {"DILSHAN-3": ago(39)}  # quiet at 29 reads as down at 39
    assert tries_left(up, {"DILSHAN-3": NOW - RETRY_RESTART_AFTER - RUNNER_UNSEEN_AFTER}, NOW) == {}
    assert tries_left(up, {"DILSHAN-3": NOW + timedelta(minutes=5)}, NOW) == {}  # a clock that went back
    assert tries_left(up, {"DILSHAN-2": ago(5)}, NOW) == {}  # no longer in Gitea's table


def test_the_restart_push_uses_fixed_words():
    text = local_text([Problem("restart_failed:feed", True, 0), Problem("restart_failed:DILSHAN-3", True, 0)], [])
    assert text == "Couldn't restart: runner DILSHAN-3, the bug watch feed. Start it by hand."
    assert local_text([], ["restart_failed:DILSHAN-3"]) == "Back to normal: running again: runner DILSHAN-3."


# -- the alarm's local check, end to end

def make_db(path, rows):
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE action_runner (id INTEGER, name TEXT, last_online INTEGER, is_disabled INTEGER, "
                   "deleted INTEGER)")
        db.executemany("INSERT INTO action_runner VALUES (?, ?, ?, ?, ?)", rows)
        db.commit()


class FakeNtfy:
    configured = True

    def __init__(self):
        self.ok = True
        self.sent = []

    async def send(self, text, urgency):
        self.sent.append((text, urgency))
        return self.ok


class FakeStarter:
    """Records each task name it is asked to start; `ok` says what schtasks would answer."""

    def __init__(self):
        self.ok = True
        self.calls = []

    async def __call__(self, name):
        self.calls.append(name)
        return self.ok


class World:
    """This PC's files in tmp_path, with a clock the test moves. Each run is one five-minute alarm tick."""

    def __init__(self, tmp_path):
        self.now = NOW
        self.ntfy = FakeNtfy()
        self.start = FakeStarter()
        self.gitea_up = True
        self.state_path = tmp_path / "office_localcheck.json"
        self.tries_path = tmp_path / "office_restarts.json"
        self.alerts_path = tmp_path / "office_alerts.json"
        self.settings = tmp_path / "settings.json"
        self.settings.write_text(json.dumps(GOOD))
        self.feed = tmp_path / "events.json"
        self.feed.write_text("{}")
        self.hq = tmp_path / "data.json"
        self.hq.write_text("{}")
        self.db = tmp_path / "gitea.db"
        make_db(self.db, [(2, "DILSHAN-2", 0, 0, None), (3, "DILSHAN-3", 0, 0, None), (1, "DILSHAN", 1, 0, None)])
        self.alive = {"feed", "hq", "DILSHAN-2", "DILSHAN-3"}  # these write or check in just before each run
        self.guard = tmp_path / "docker_guard_state.json"  # not there: no pause (#1648)

    def pause(self, kind):
        self.guard.write_text(json.dumps({"paused_by": kind, "since": 1.0, "runners": ["DILSHAN-2", "DILSHAN-3"]}))

    def touch(self, key, minutes_ago):
        when = self.now - timedelta(minutes=minutes_ago)
        if key in ("feed", "hq"):
            path = self.feed if key == "feed" else self.hq
            if path.exists():
                os.utime(path, (when.timestamp(), when.timestamp()))
            return
        with closing(sqlite3.connect(self.db)) as db:  # by row id: an old row with the same name keeps its time
            db.execute("UPDATE action_runner SET last_online = ? WHERE id = ?",
                       (int(when.timestamp()), {"DILSHAN-2": 2, "DILSHAN-3": 3}[key]))
            db.commit()

    def stop(self, key, minutes_ago):
        """`key` last wrote or checked in this long ago, and stays silent until `back`."""
        self.alive.discard(key)
        self.touch(key, minutes_ago)

    def back(self, key):
        self.alive.add(key)

    async def run(self, minutes=0, **kw):
        self.now += timedelta(minutes=minutes)
        for key in self.alive:
            self.touch(key, 0)
        kw.setdefault("start", self.start)
        kw.setdefault("guard_state", self.guard)
        return await local_check(state_path=self.state_path, tries_path=self.tries_path, now=self.now,
                                 gitea_up=self.gitea_up, channel=self.ntfy, alerts_path=self.alerts_path,
                                 settings=self.settings, feed=self.feed, runner_db=self.db, hq=self.hq, **kw)

    def saved(self):
        return json.loads(self.state_path.read_text())

    def pushes(self):
        return [text for text, _ in self.ntfy.sent]


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


async def test_a_healthy_pc_pushes_and_starts_nothing(world):
    out = await world.run()
    assert out == "local check: problems: none; back to normal: none; restarts: none; push: none needed"
    assert world.ntfy.sent == [] and world.start.calls == [] and not world.tries_path.exists()


async def test_a_broken_settings_file_is_pushed_once_and_once_when_fixed(world):
    world.settings.write_text("x" + json.dumps(GOOD))
    out = await world.run()
    assert "settings_invalid" in out and len(world.ntfy.sent) == 1 and world.ntfy.sent[0][1] is Urgency.URGENT
    await world.run(5)
    await world.run(60)
    assert len(world.ntfy.sent) == 1
    world.settings.write_text(json.dumps(GOOD))
    await world.run(5)
    assert world.pushes()[-1] == "Back to normal: the office settings file is valid again."
    assert world.start.calls == []  # nothing restarts a settings file


async def test_a_missing_key_is_pushed_by_name(world):
    world.settings.write_text(json.dumps({"hooks": {}}))
    await world.run()
    assert world.pushes() == ["The office settings file is missing: permissions."]


async def test_a_missing_settings_file_is_unknown_and_said_so(world):
    world.settings.unlink()
    out = await world.run()
    assert out.startswith("local check: settings unknown; problems: none") and world.ntfy.sent == []


async def test_no_value_from_the_settings_file_reaches_the_output_the_push_or_the_state(world):
    world.settings.write_text(json.dumps({"permissions": SECRET}) + "x")
    out = await world.run()
    world.settings.write_text(json.dumps({"permissions": SECRET}))
    out += await world.run(5)
    seen = out + " ".join(world.pushes()) + world.state_path.read_text()
    assert SECRET not in seen and "settings_keys" in out


async def test_a_stale_feed_is_restarted_and_the_next_run_sees_it_back(world):
    world.stop("feed", 6)
    out = await world.run()
    assert "feed_stale" in out and "restarts: feed started" in out
    assert world.start.calls == [RESTARTABLE["feed"]]
    assert world.ntfy.sent[0][1] is Urgency.NORMAL
    world.back("feed")  # the task writes again after the start
    out = await world.run(5)
    assert "restart_failed" not in out and world.start.calls == [RESTARTABLE["feed"]]
    assert world.pushes()[-1] == "Back to normal: the bug watch feed is writing again."
    assert json.loads(world.tries_path.read_text())["tried"] == {}  # back up: its tries are forgotten


async def test_stale_hq_data_is_pushed_once_and_once_when_fresh_again(world):
    """The 6 Nov gap (#1441): 8:53pm data still the newest at 9:11pm and later. Nothing is restarted for it."""
    world.stop("hq", 21)
    out = await world.run()
    assert "problems: hq_stale" in out and "restarts: none" in out and world.start.calls == []
    assert world.pushes() == ["HQ data is 21 minutes old: the dashboard refresh is late or stuck."]
    assert world.ntfy.sent[0][1] is Urgency.NORMAL
    for _ in range(6):  # half an hour more of it: told once, not every run
        await world.run(5)
    assert len(world.ntfy.sent) == 1
    world.back("hq")
    out = await world.run(5)
    assert "back to normal: hq_stale" in out
    assert world.pushes()[-1] == "Back to normal: HQ data is fresh again." and len(world.ntfy.sent) == 2


async def test_hq_data_nineteen_minutes_old_is_not_pushed(world):
    world.stop("hq", 19)
    out = await world.run()
    assert out.endswith("push: none needed") and world.ntfy.sent == []


async def test_missing_hq_data_is_pushed_as_stale(world):
    world.hq.unlink()
    out = await world.run()
    assert "problems: hq_stale" in out and "unknown" not in out
    assert world.pushes() == ["HQ data is missing: the dashboard refresh hasn't written data.json."]
    world.hq.write_text("{}")
    await world.run(5)
    assert world.pushes()[-1] == "Back to normal: HQ data is fresh again."


async def test_dry_run_reports_stale_hq_data_and_sends_nothing(world):
    world.stop("hq", 30)
    out = await world.run(dry_run=True)
    assert "hq_stale" in out and "would send: HQ data is 30 minutes old" in out
    assert world.ntfy.sent == [] and not world.state_path.exists()


async def test_the_alarm_watches_hq_data_at_its_path(monkeypatch, tmp_path):
    monkeypatch.setenv("ARVEX_HQ_DATA", str(tmp_path / "data.json"))  # not there
    monkeypatch.setenv("ARVEX_BUG_FEED", str(tmp_path / "none.json"))
    monkeypatch.setenv("ARVEX_OFFICE_SETTINGS", str(tmp_path / "none.json"))
    monkeypatch.setenv("ARVEX_GITEA_DB", str(tmp_path / "none.db"))
    out = await office_alarm._local(tmp_path, True, None, True)
    assert "problems: hq_stale" in out
    office = PureWindowsPath(office_alarm.BUG_FEED).parent.parent
    assert PureWindowsPath(office_alarm.HQ_DATA) == office / "data.json"  # HQ's /office/data.json


async def test_a_start_that_fails_is_pushed_on_the_same_run(world):
    world.stop("DILSHAN-3", 15)
    world.start.ok = False
    out = await world.run()
    assert "restarts: DILSHAN-3 failed" in out
    assert world.pushes() == ["Runners not seen for over 10 minutes: DILSHAN-3. "
                              "Couldn't restart: runner DILSHAN-3. Start it by hand."]


async def test_still_down_on_the_next_run_after_a_start_is_a_failed_restart(world):
    world.stop("DILSHAN-2", 15)
    await world.run()
    assert world.start.calls == [RESTARTABLE["DILSHAN-2"]] and "Couldn't restart" not in world.pushes()[0]
    out = await world.run(5)
    assert "restart_failed:DILSHAN-2" in out and world.start.calls == [RESTARTABLE["DILSHAN-2"]]  # one try, no more
    assert "Couldn't restart: runner DILSHAN-2" in world.pushes()[-1] and len(world.ntfy.sent) == 2


async def test_it_tries_again_every_half_hour_and_pushes_nothing_new(world):
    world.stop("DILSHAN-2", 15)
    for _ in range(12):  # an hour of five-minute runs, the runner never back
        await world.run(5)
    assert world.start.calls == [RESTARTABLE["DILSHAN-2"]] * 2 and len(world.ntfy.sent) == 2
    world.back("DILSHAN-2")
    await world.run(5)
    assert world.pushes()[-1] == ("Back to normal: runners seen again: DILSHAN-2. "
                                  "Back to normal: running again: runner DILSHAN-2.")
    assert world.saved()["problems"] == {}


async def test_a_runner_that_dies_again_within_half_an_hour_of_a_start_is_a_failed_restart(world):
    """18 Nov (#1704): DILSHAN-3 went red although the alarm restarts it. A runner that checks in once after a start
    and dies again used to forget its try and be restarted quietly in a loop; now it is pushed as restart_failed."""
    world.stop("DILSHAN-3", 15)
    await world.run()
    world.back("DILSHAN-3")
    await world.run(5)
    assert world.pushes()[-1] == "Back to normal: runners seen again: DILSHAN-3."
    assert "DILSHAN-3" in json.loads(world.tries_path.read_text())["tried"]  # up, but its start is kept
    world.stop("DILSHAN-3", 0)
    out = await world.run(10)  # 15 minutes after the start, not seen for 10
    assert "restart_failed:DILSHAN-3" in out and "restarts: none" in out
    assert world.start.calls == [RESTARTABLE["DILSHAN-3"]]  # not started again in a loop
    assert "Couldn't restart: runner DILSHAN-3. Start it by hand." in world.pushes()[-1]
    await world.run(15)  # half an hour after the first start: tried again, still pushed as failed
    assert world.start.calls == [RESTARTABLE["DILSHAN-3"]] * 2
    assert "restart_failed:DILSHAN-3" in world.saved()["problems"]


async def test_a_runner_last_seen_25_minutes_after_a_start_is_still_a_failed_restart(world):
    """It reads as up until 10 minutes after its last check-in, past the 30 minutes since the start (#1704 review)."""
    world.stop("DILSHAN-3", 15)
    await world.run()
    world.back("DILSHAN-3")
    for _ in range(5):
        await world.run(5)
    world.stop("DILSHAN-3", 0)  # last seen 25 minutes after the start
    out = await world.run(5)
    assert "problems: none" in out and "DILSHAN-3" in json.loads(world.tries_path.read_text())["tried"]
    out = await world.run(5)  # 35 minutes after the start, not seen for 10: due again, and a failed restart
    assert "restart_failed:DILSHAN-3" in out
    assert world.start.calls == [RESTARTABLE["DILSHAN-3"]] * 2
    assert "Couldn't restart: runner DILSHAN-3. Start it by hand." in world.pushes()[-1]


async def test_a_runner_up_for_40_minutes_after_a_start_forgets_it(world):
    world.stop("DILSHAN-3", 15)
    await world.run()
    world.back("DILSHAN-3")
    for _ in range(8):
        await world.run(5)
    assert json.loads(world.tries_path.read_text())["tried"] == {}
    world.stop("DILSHAN-3", 0)
    out = await world.run(10)  # a new outage, long after: a plain restart, not a failed one
    assert "restarts: DILSHAN-3 started" in out and "restart_failed" not in out


async def test_one_try_per_problem_per_run(world):
    for key in RESTARTABLE:
        world.stop(key, 30)
    await world.run()
    assert sorted(world.start.calls) == sorted(RESTARTABLE.values())
    assert len(world.ntfy.sent) == 1  # one push for the whole run


async def test_dry_run_starts_and_saves_nothing(world):
    world.stop("feed", 30)
    out = await world.run(dry_run=True)
    assert "restarts: dry run, would start feed" in out and "would send" in out
    assert world.start.calls == [] and not world.tries_path.exists() and not world.state_path.exists()


async def test_with_restarts_off_it_still_pushes_but_starts_nothing(world):
    world.stop("feed", 30)
    out = await world.run(start=None)
    assert "restarts: off, would start feed" in out and len(world.ntfy.sent) == 1
    out = await world.run(5, start=None)
    assert "restart_failed" not in out and len(world.ntfy.sent) == 1  # nothing tried, so nothing failed


async def test_with_gitea_down_runners_are_unknown_and_not_restarted(world):
    world.stop("DILSHAN-2", 30)
    world.gitea_up = False
    out = await world.run()
    assert "runners unknown" in out and world.start.calls == [] and world.ntfy.sent == []


@pytest.mark.parametrize("kind", ["disk", "plan", "guard"])
async def test_runners_the_docker_guard_paused_stay_stopped_while_the_feed_still_restarts(world, kind):
    """13 and 14 Nov (#1648): the guard paused the runners for low disk and the alarm started them again."""
    world.pause(kind)
    world.stop("DILSHAN-2", 30)
    world.stop("DILSHAN-3", 30)
    world.stop("feed", 30)
    out = await world.run()
    assert world.start.calls == [RESTARTABLE["feed"]]  # the feed is not a runner: it restarts as before
    assert f"runner start skipped: docker guard paused ({kind}): DILSHAN-2, DILSHAN-3; " in out
    assert world.pushes() == ["The bug watch feed has not written for 30 minutes."]  # no "runner down"
    for _ in range(12):  # an hour of it: still nothing started and nothing told about the runners
        await world.run(5)
    assert set(world.start.calls) == {RESTARTABLE["feed"]}  # retried every half hour; never a runner
    assert not any("Runner" in text or "runner" in text for text in world.pushes())


async def test_after_the_guard_clears_a_runner_still_down_is_started_again(world):
    world.pause("disk")
    world.stop("DILSHAN-2", 30)
    await world.run()
    assert world.start.calls == []
    world.guard.write_text("{}")  # docker_guard.py's resume saves an empty state
    out = await world.run(5)
    assert world.start.calls == [RESTARTABLE["DILSHAN-2"]] and "restarts: DILSHAN-2 started" in out
    assert "skipped" not in out


async def test_a_runner_told_down_before_the_pause_gets_no_false_back_to_normal(world):
    world.stop("DILSHAN-2", 15)
    world.start.ok = False
    await world.run()
    assert len(world.ntfy.sent) == 1
    world.pause("disk")
    for _ in range(8):  # past the half-hour retry: no second start while paused
        out = await world.run(5)
        assert "back to normal: none" in out
    assert world.start.calls == [RESTARTABLE["DILSHAN-2"]]
    assert len(world.ntfy.sent) == 1  # left open, not cleared or told again
    assert set(world.saved()["problems"]) == {"runner_unseen:DILSHAN-2", "restart_failed:DILSHAN-2"}


async def test_a_corrupt_guard_file_does_not_stop_the_restarts(world, capsys):
    world.guard.write_text('{"paused_by": "di')
    world.stop("DILSHAN-2", 30)
    out = await world.run()
    assert world.start.calls == [RESTARTABLE["DILSHAN-2"]] and "skipped" not in out
    printed = capsys.readouterr().out
    assert "WARNING docker guard state: STATE FILE" in printed and "unreadable" in printed
    assert world.guard.exists()  # left for the guard to move aside, never moved by the alarm


async def test_a_paused_office_with_runners_up_logs_no_skip(world):
    world.pause("plan")
    out = await world.run()
    assert out == "local check: problems: none; back to normal: none; restarts: none; push: none needed"


def test_hold_paused_runners_leaves_the_feed_and_runners_it_never_saw():
    results = {"feed_stale": Problem("feed_stale", False, 30),
               "runner_unseen:DILSHAN-2": Problem("runner_unseen:DILSHAN-2", True, 30),
               "runner_unseen:DILSHAN-3": None, "runner_unseen:PRIVATE": Problem("runner_unseen:PRIVATE", True, 30)}
    assert hold_paused_runners(results) == ["DILSHAN-2"]
    assert results["runner_unseen:DILSHAN-2"] is UNKNOWN and results["runner_unseen:DILSHAN-3"] is UNKNOWN
    assert isinstance(results["feed_stale"], Problem) and isinstance(results["runner_unseen:PRIVATE"], Problem)


async def test_the_alarm_reads_the_guard_state_where_docker_guard_writes_it(monkeypatch, tmp_path):
    seen = {}

    async def fake_local_check(**kw):
        seen.update(kw)
        return "ok"

    monkeypatch.setattr(office_alarm, "local_check", fake_local_check)
    await office_alarm._local(tmp_path, True, None, True)
    assert seen["guard_state"] == office_alarm.DOCKER_GUARD_STATE
    assert PureWindowsPath(office_alarm.DOCKER_GUARD_STATE) == PureWindowsPath(
        r"C:\gitea\office-tools\docker_guard_state.json")


async def test_the_6_nov_outage_pushes_within_fifteen_minutes(world, tmp_path):
    """Both runners last checked in at 10:59 and were back at 12:06 (#1376). The alarm runs every 5 minutes. Restarts
    are off here, as nothing restarted them that day; one old duplicate row of DILSHAN-2 is in the table too."""
    with closing(sqlite3.connect(world.db)) as db:
        db.execute("INSERT INTO action_runner VALUES (9, 'DILSHAN-2', ?, 0, NULL)",
                   (int(ago(60 * 24 * 9).timestamp()),))
        db.commit()
    world.now = datetime(2026, 11, 6, 10, 55, tzinfo=timezone.utc)
    stop = datetime(2026, 11, 6, 10, 59, tzinfo=timezone.utc)
    back = datetime(2026, 11, 6, 12, 6, tzinfo=timezone.utc)
    pushed_at = []
    while world.now < datetime(2026, 11, 6, 12, 15, tzinfo=timezone.utc):
        for name in ("DILSHAN-2", "DILSHAN-3"):
            if stop <= world.now < back:
                world.alive.discard(name)
                world.touch(name, (world.now - stop).total_seconds() / 60)
            else:
                world.back(name)
        before = len(world.ntfy.sent)
        await world.run(start=None)
        pushed_at += [world.now] * (len(world.ntfy.sent) - before)
        world.now += timedelta(minutes=5)
    assert len(pushed_at) == 2 and pushed_at[0] - stop <= timedelta(minutes=15)
    assert world.pushes()[0] == "Runners not seen for over 10 minutes: DILSHAN-2, DILSHAN-3."
    assert world.ntfy.sent[0][1] is Urgency.URGENT
    assert world.pushes()[1] == "Back to normal: runners seen again: DILSHAN-2, DILSHAN-3."


async def test_the_state_holds_only_ids_and_times(world):
    world.stop("feed", 30)
    await world.run()
    assert set(world.saved()) == {"v", "problems", "cooldown", "last_run"}
    assert set(world.saved()["problems"]) == {"feed_stale"}
    assert json.loads(world.tries_path.read_text()) == {"v": 1, "tried": {"feed": iso(NOW)}}


async def test_a_broken_tries_file_is_no_tries(world):
    world.tries_path.write_text('{"v": 1, "tried": {"feed": "soon", "rm -rf": "2026-11-06T00:00:00Z"}}')
    world.stop("feed", 30)
    await world.run()
    assert world.start.calls == [RESTARTABLE["feed"]]  # never a name from the file


async def test_a_push_that_failed_is_sent_next_run_without_a_second_start(world):
    world.stop("feed", 30)
    world.ntfy.ok = False
    await world.run()
    world.ntfy.ok = True
    out = await world.run(5)  # still down: the push goes now, and the start counts as failed
    assert world.start.calls == [RESTARTABLE["feed"]] and "push: sent" in out
    assert "feed_stale" in out and "restart_failed:feed" in out


# -- the real starter

class FakeProc:
    def __init__(self, code=0, hang=False):
        self.code, self.hang, self.killed = code, hang, False

    async def wait(self):
        if self.hang and not self.killed:
            await asyncio.Event().wait()
        return self.code

    def kill(self):
        self.killed = True


@pytest.fixture
def spawned(monkeypatch):
    calls = []
    proc = FakeProc()

    async def fake_exec(*args, **kw):
        calls.append((args, kw))
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    return calls, proc


async def test_start_task_runs_schtasks_with_list_args_for_a_known_name(spawned):
    calls, _ = spawned
    assert await start_task(RESTARTABLE["DILSHAN-3"]) is True
    (args, kw), = calls
    assert args == ("schtasks", "/Run", "/TN", RESTARTABLE["DILSHAN-3"]) and "shell" not in kw


@pytest.mark.parametrize("name", ["ARVEX office alarm", "DILSHAN-3", "x & del C:\\", ""])
async def test_start_task_refuses_any_name_not_in_the_list(spawned, name):
    calls, _ = spawned
    assert await start_task(name) is False and calls == []


async def test_start_task_is_false_on_a_non_zero_exit(spawned):
    _, proc = spawned
    proc.code = 1  # "Access is denied", or no such task
    assert await start_task(RESTARTABLE["feed"]) is False


async def test_start_task_gives_up_on_a_hung_schtasks(spawned, monkeypatch):
    _, proc = spawned
    proc.hang = True
    monkeypatch.setattr(office_alarm, "START_TIMEOUT", 0)
    assert await start_task(RESTARTABLE["feed"]) is False and proc.killed


async def test_start_task_without_schtasks_is_false(monkeypatch):
    async def missing(*args, **kw):
        raise FileNotFoundError("schtasks")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", missing)
    assert await start_task(RESTARTABLE["feed"]) is False


@pytest.mark.parametrize("switch, started", [("off", False), ("OFF ", False), ("", True), ("on", True)])
async def test_the_kill_switch(monkeypatch, tmp_path, switch, started):
    calls = []

    async def fake_start(name):
        calls.append(name)
        return True

    feed = tmp_path / "events.json"
    feed.write_text("{}")
    os.utime(feed, (0, 0))
    monkeypatch.setattr(office_alarm, "start_task", fake_start)
    monkeypatch.setenv("ARVEX_OFFICE_RESTART", switch)
    monkeypatch.setenv("ARVEX_BUG_FEED", str(feed))
    monkeypatch.setenv("ARVEX_OFFICE_SETTINGS", str(tmp_path / "none.json"))
    monkeypatch.setenv("ARVEX_GITEA_DB", str(tmp_path / "none.db"))
    out = await office_alarm._local(tmp_path, True, None, False)
    assert "feed_stale" in out and calls == ([RESTARTABLE["feed"]] if started else [])


def test_the_feed_default_is_the_feeds_own_output():
    from scripts.bug_watch_feed import DEFAULT_OUT

    assert office_alarm.BUG_FEED == DEFAULT_OUT


def test_the_expected_keys_are_fixed_names():
    assert SETTINGS_KEYS == ("permissions", "hooks")


def test_runner_tasks_match_the_docker_guard():
    """#1557: the alarm and docker_guard once named different tasks for one runner, so the alarm's restart of a
    stopped runner could never find its task. One name per runner."""
    import importlib.util
    import pathlib

    path = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc" / "docker_guard.py"
    spec = importlib.util.spec_from_file_location("docker_guard_names", path)
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    assert {name: RESTARTABLE[name] for name in guard.TASKS} == guard.TASKS
    # pinned too, so both files cannot drift together to a wrong name
    assert guard.TASKS == {"DILSHAN-2": "ARVEX runner 2", "DILSHAN-3": "ARVEX runner 3"}
