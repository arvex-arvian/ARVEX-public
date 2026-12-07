"""Disk guard (#1529): the push decision, and the run around it with a fake disk and a fake ntfy."""

import importlib.util
import json
import pathlib
from types import SimpleNamespace

import pytest

spec = importlib.util.spec_from_file_location(
    "disk_guard", pathlib.Path(__file__).parents[1] / "scripts" / "disk_guard.py")
dg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dg)

NOW = 1_000_000.0


def test_plenty_of_space_sends_nothing():
    assert dg.decide(56.0, 20.0, 0, False, NOW) == (None, False)


def test_under_the_limit_pushes_with_the_free_space():
    text, low = dg.decide(19.0, 20.0, 0, False, NOW)
    assert low and "19.0 GB free" in text and "limit 20 GB" in text


def test_still_low_pushes_at_most_every_two_hours():
    assert dg.decide(18.0, 20.0, NOW - 3600, True, NOW) == (None, True)
    assert dg.decide(18.0, 20.0, NOW - 7199, True, NOW) == (None, True)
    text, low = dg.decide(18.0, 20.0, NOW - 7200, True, NOW)
    assert low and text


def test_back_above_the_limit_sends_one_all_clear():
    text, low = dg.decide(25.0, 20.0, NOW - 600, True, NOW)
    assert not low and "back to normal" in text
    assert dg.decide(25.0, 20.0, NOW - 600, False, NOW) == (None, False)


@pytest.mark.parametrize("raw, limit", [
    (None, 20.0), ("", 20.0), ("abc", 20.0), ("nan", 20.0), ("inf", 20.0), ("0", 20.0), ("-5", 20.0), ("30", 30.0),
])
def test_a_bad_limit_falls_back_to_20_gb(raw, limit):
    assert dg.parse_limit(raw) == limit


class FakeChannel:
    def __init__(self, configured=True, ok=True):
        self.configured, self.ok, self.sent, self.closed = configured, ok, [], False

    async def send(self, text, urgency):
        self.sent.append(text)
        return self.ok

    async def close(self):
        self.closed = True


@pytest.fixture
def guard(tmp_path, monkeypatch):
    """Runs main() with `free` GB on a fake drive, the state in tmp_path and the given fake channel."""
    monkeypatch.setattr(dg, "STATE_FILE", tmp_path / "disk_guard.json")
    monkeypatch.setattr(dg, "load_env_file", lambda path: None)
    monkeypatch.delenv("ARVEX_DISK_MIN_GB", raising=False)

    async def run(free, channel=None, args=()):
        monkeypatch.setattr(dg.shutil, "disk_usage", lambda drive: SimpleNamespace(free=free * dg.GB))
        monkeypatch.setattr(dg, "_ntfy", lambda: channel)
        return await dg.main(list(args))

    return run


def saved(tmp_path):
    return json.loads((tmp_path / "disk_guard.json").read_text(encoding="utf-8"))


async def test_a_sent_push_saves_low_and_the_time(guard, tmp_path):
    channel = FakeChannel()
    assert await guard(19.0, channel) == 0
    assert len(channel.sent) == 1 and channel.closed
    state = saved(tmp_path)
    assert state["low"] is True and state["last_push"] > 0
    second = FakeChannel()
    await guard(19.0, second)  # within 2 hours: held back
    assert second.sent == []


async def test_a_failed_push_saves_nothing_so_the_next_run_retries(guard, tmp_path):
    failing = FakeChannel(ok=False)
    await guard(19.0, failing)
    assert len(failing.sent) == 1 and failing.closed and not (tmp_path / "disk_guard.json").exists()
    retry = FakeChannel()
    await guard(19.0, retry)
    assert len(retry.sent) == 1


async def test_a_channel_that_is_not_configured_never_sends(guard, tmp_path):
    channel = FakeChannel(configured=False)  # e.g. an http:// ARVEX_NTFY_URL
    await guard(19.0, channel)
    assert channel.sent == [] and channel.closed and not (tmp_path / "disk_guard.json").exists()


async def test_a_dry_run_sends_and_saves_nothing(guard, tmp_path, capsys):
    channel = FakeChannel()
    assert await guard(19.0, channel, ["--dry-run"]) == 0
    assert channel.sent == [] and not (tmp_path / "disk_guard.json").exists()
    assert "would send" in capsys.readouterr().out


async def test_a_failed_all_clear_still_clears_low(guard, tmp_path):
    (tmp_path / "disk_guard.json").write_text(json.dumps({"low": True, "last_push": 5.0}), encoding="utf-8")
    channel = FakeChannel(ok=False)
    await guard(25.0, channel)
    assert len(channel.sent) == 1 and saved(tmp_path) == {"low": False, "last_push": 5.0}


async def test_a_failed_state_save_does_not_crash_the_run(guard, monkeypatch, capsys):
    def broken(path, text):
        raise OSError("disk full")

    monkeypatch.setattr(dg, "save_atomic", broken)
    assert await guard(19.0, FakeChannel()) == 0
    assert "couldn't save" in capsys.readouterr().out


async def test_an_unreadable_drive_is_one_line_and_exit_1(guard, monkeypatch, capsys):
    def missing(drive):
        raise FileNotFoundError(drive)

    monkeypatch.setattr(dg.shutil, "disk_usage", missing)
    assert await dg.main(["--drive", "X:\\"]) == 1  # the guard fixture already keeps .env and the state out
    assert "can't read free space on X:" in capsys.readouterr().out
