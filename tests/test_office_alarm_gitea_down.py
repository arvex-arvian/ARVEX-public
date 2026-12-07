"""#1692: the office alarm tells "Gitea down" only once it has lasted 5 minutes, and never while the nightly backup's
fresh backup.lock says the dump has Gitea stopped. Fake probe and clock; Gitea itself is never read while it is down."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from arvex.watch.gitea import GiteaError
from scripts import office_alarm
from scripts.office_alarm import run_once

NOW = datetime(2026, 11, 21, 2, 0, tzinfo=timezone.utc)


def iso(when):
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeNtfy:
    configured = True

    def __init__(self):
        self.sent = []

    async def send(self, text, urgency):
        self.sent.append(text)
        return True


class NoOffice:
    """Gitea answers /api/healthz but the office can't be read: every other check is UNKNOWN."""

    async def call(self, method, path, params=None, body=None):
        raise GiteaError(503)


class Night:
    """Gitea up or down, a backup.lock or none, and a clock the test moves."""

    def __init__(self, tmp_path):
        self.now = NOW
        self.up = False
        self.ntfy = FakeNtfy()
        self.state = tmp_path / "office_alarm.json"
        self.lock = tmp_path / "backup.lock"

    async def probe(self):
        return self.up

    async def no_wait(self, _):
        pass

    def take_lock(self, minutes_ago=0):
        start = self.now - timedelta(minutes=minutes_ago)
        self.lock.write_text(json.dumps({"pid": 4321, "pid_start": iso(start), "start": iso(start)}))

    async def run(self, minutes=0):
        self.now += timedelta(minutes=minutes)
        return await run_once(state_path=self.state, now=self.now, probe=self.probe, channel=self.ntfy,
                              gitea=NoOffice(), alerts_path=self.state.parent / "alerts.json", sleep=self.no_wait,
                              backup_lock=self.lock)


@pytest.fixture
def night(tmp_path):
    return Night(tmp_path)


async def test_a_blip_under_five_minutes_says_nothing_at_all(night):
    await night.run()
    night.up = True
    await night.run(3)
    await night.run(5)
    assert night.ntfy.sent == []  # not "down", and no "back to normal" for something never told


async def test_down_for_five_minutes_is_told_once(night):
    assert "problems: none" in await night.run()
    assert "gitea_down" in await night.run(5)
    await night.run(5)
    assert night.ntfy.sent == ["Gitea has stopped answering."]


async def test_the_backup_dump_is_never_told_and_the_wait_starts_when_its_lock_goes(night):
    night.take_lock()
    for _ in range(8):  # the backup has Gitea stopped for 40 minutes
        await night.run(5)
    assert night.ntfy.sent == []
    night.lock.unlink()  # the backup ended but Gitea stayed down
    await night.run(5)
    assert night.ntfy.sent == []  # its 5 minutes start now, not at 2am
    await night.run(5)
    assert night.ntfy.sent == ["Gitea has stopped answering."]


async def test_a_lock_an_hour_old_is_a_dead_backup_and_is_told(night):
    night.take_lock(minutes_ago=61)
    await night.run()
    await night.run(5)
    assert night.ntfy.sent == ["Gitea has stopped answering."]


@pytest.mark.parametrize("text", ["{not json", "[]", '{"start": "yesterday"}', "x" * 5000])
async def test_a_broken_lock_never_hides_an_outage(night, text):
    night.lock.write_text(text)
    await night.run()
    await night.run(5)
    assert night.ntfy.sent == ["Gitea has stopped answering."]


async def test_a_lock_dated_in_the_future_never_hides_an_outage(night):
    night.take_lock(minutes_ago=-30)  # a clock that jumped: never fresh
    await night.run()
    await night.run(5)
    assert night.ntfy.sent == ["Gitea has stopped answering."]


def test_read_backup_lock(tmp_path):
    from arvex.watch.office_read import read_backup_lock

    lock = tmp_path / "backup.lock"
    assert read_backup_lock(None) is None and read_backup_lock(lock) is None
    lock.write_text('﻿{"pid": 1, "pid_start": "2026-11-21T02:00:00Z", "start": "2026-11-21T02:00:01Z"}',
                    encoding="utf-8")
    assert read_backup_lock(lock) == datetime(2026, 11, 21, 2, 0, 1, tzinfo=timezone.utc)


def test_the_alarm_reads_the_lock_next_to_the_backup_window(monkeypatch, tmp_path):
    monkeypatch.setattr(office_alarm, "load_env_file", lambda path: None)
    monkeypatch.setenv("ARVEX_GITEA_TOKEN", "gt_SENTINEL_TOKEN")
    monkeypatch.setenv("ARVEX_BACKUP_WINDOW", str(tmp_path / "backups" / "last-window.json"))
    seen = {}

    async def stop(**kw):
        seen.update(kw)
        raise office_alarm.Setup("stop here")

    monkeypatch.setattr(office_alarm, "run_once", stop)
    assert office_alarm.main(["--data-dir", str(tmp_path)]) == 2
    assert seen["backup_lock"] == tmp_path / "backups" / "backup.lock"
