"""Watch feed (#1504): ARVEX starts the HQ WATCH feed when its file is stale. No real process is started."""

import asyncio
import logging
import os
import subprocess
import time

import pytest

from arvex.skills import SkillContext
from arvex.skills import watch_feed as wf


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    monkeypatch.setenv("ARVEX_WATCH_FEED", "1")  # conftest turns it off for every other test


class FakeFeed:
    def __init__(self, code=None, stops=True):
        self.returncode = code
        self.stops = stops
        self.terminated = False

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True
        if self.stops:
            self.returncode = 1

    def wait(self, timeout=None):
        if self.returncode is None:
            raise subprocess.TimeoutExpired("feed", timeout)
        return self.returncode


def skill(starts, make=FakeFeed):
    def start(out):
        starts.append(make())
        return starts[-1]

    return wf.WatchFeedSkill(start=start)


def stale(out):
    out.write_text("{}")
    old = time.time() - 600
    os.utime(out, (old, old))


def test_a_fresh_file_starts_nothing(tmp_path, monkeypatch):
    out = tmp_path / "events.json"
    out.write_text("{}")
    monkeypatch.setenv("ARVEX_WATCH_FEED_OUT", str(out))
    starts = []
    assert skill(starts).setup(SkillContext())
    assert starts == []


def test_a_stale_or_missing_file_starts_the_feed(tmp_path, monkeypatch):
    out = tmp_path / "events.json"
    monkeypatch.setenv("ARVEX_WATCH_FEED_OUT", str(out))
    starts = []
    s = skill(starts, make=lambda: FakeFeed(code=0))  # the first one ended
    assert s.setup(SkillContext()) and len(starts) == 1
    stale(out)
    assert s.tick() and len(starts) == 2


def test_a_feed_that_runs_but_doesnt_write_is_stopped_before_the_next(tmp_path, monkeypatch, caplog):
    out = tmp_path / "events.json"
    monkeypatch.setenv("ARVEX_WATCH_FEED_OUT", str(out))
    starts = []
    s = skill(starts)
    assert s.setup(SkillContext())
    stale(out)
    with caplog.at_level(logging.WARNING):
        assert s.tick()
    assert starts[0].terminated and not starts[1].terminated
    assert sum(f.poll() is None for f in starts) == 1  # never two feeds at once
    assert "stopping it" in caplog.text


def test_a_feed_that_wont_stop_gets_no_second_feed_next_to_it(tmp_path, monkeypatch, caplog):
    out = tmp_path / "events.json"
    monkeypatch.setenv("ARVEX_WATCH_FEED_OUT", str(out))
    starts = []
    s = skill(starts, make=lambda: FakeFeed(stops=False))
    assert s.setup(SkillContext())
    stale(out)
    with caplog.at_level(logging.WARNING):
        assert not s.tick()
        assert not s.tick()  # the next check tries to stop the same one again
    assert len(starts) == 1 and starts[0].terminated and "didn't stop" in caplog.text


def test_a_feed_that_stopped_logs_its_exit_code(tmp_path, monkeypatch, caplog):
    out = tmp_path / "events.json"
    monkeypatch.setenv("ARVEX_WATCH_FEED_OUT", str(out))
    starts = []
    s = skill(starts, make=lambda: FakeFeed(code=2))
    assert s.setup(SkillContext())
    stale(out)
    with caplog.at_level(logging.WARNING):
        assert s.tick()
    assert "exit code 2" in caplog.text and not starts[0].terminated


def test_off_when_not_the_office_pc(tmp_path, monkeypatch):
    monkeypatch.setenv("ARVEX_WATCH_FEED_OUT", str(tmp_path / "missing-folder" / "events.json"))
    starts = []
    assert not skill(starts).setup(SkillContext()) and starts == []


def test_can_be_turned_off(tmp_path, monkeypatch):
    monkeypatch.setenv("ARVEX_WATCH_FEED", "0")
    monkeypatch.setenv("ARVEX_WATCH_FEED_OUT", str(tmp_path / "events.json"))
    starts = []
    assert not skill(starts).setup(SkillContext()) and starts == []


def test_the_command_runs_the_repo_script_in_a_loop(tmp_path):
    cmd = wf.feed_command(tmp_path / "e.json", tmp_path)
    assert cmd[1].endswith("bug_watch_feed.py") and cmd[-2:] == ["--loop", "60"]
    assert cmd[cmd.index("--out") + 1] == str(tmp_path / "e.json")


def test_the_feed_gets_no_secrets():
    env = wf.feed_env({"ANTHROPIC_API_KEY": "x", "GITEA_TOKEN": "y", "PATH": "/bin", "SYSTEMROOT": "C:\\Windows"})
    assert env == {"PATH": "/bin", "SYSTEMROOT": "C:\\Windows"}


def test_a_failed_start_is_logged_not_raised(tmp_path, monkeypatch):
    monkeypatch.setenv("ARVEX_WATCH_FEED_OUT", str(tmp_path / "events.json"))

    def boom(out):
        raise OSError("no python")

    s = wf.WatchFeedSkill(start=boom)
    assert s.setup(SkillContext()) and s.starts == 0


def test_the_loop_checks_again_after_a_failed_check_and_close_stops_it(tmp_path, monkeypatch):
    monkeypatch.setenv("ARVEX_WATCH_FEED_OUT", str(tmp_path / "events.json"))
    calls = []

    def start(out):
        calls.append(out)
        if len(calls) == 2:
            raise RuntimeError("bad check")  # not an OSError: the loop itself must survive it
        return FakeFeed(code=0)

    async def run():
        slept = asyncio.Event()
        sleeps = []

        async def sleep(seconds):
            sleeps.append(seconds)
            if len(sleeps) >= 3:
                slept.set()
                await asyncio.Event().wait()  # park here until close()

        s = wf.WatchFeedSkill(start=start, sleep=sleep)
        assert s.setup(SkillContext())
        await asyncio.wait_for(slept.wait(), 5)
        task = s._task
        await s.close()
        return sleeps, task

    sleeps, task = asyncio.run(run())
    assert len(calls) == 3  # setup, the failed check, and the check after it
    assert sleeps == [wf.CHECK_SECONDS] * 3
    assert task.cancelled()
