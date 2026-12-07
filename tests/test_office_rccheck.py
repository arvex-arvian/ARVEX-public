"""The office alarm's rc check (#1121): this laptop's own Remote Control heartbeat, a fake ntfy and a fake clock."""

import json
from datetime import datetime, timedelta, timezone

from arvex.notify import Urgency
from arvex.watch.office_state import fresh_state
from arvex.watch.rc_warm import Beat, save_beat, save_setting
from scripts import office_alarm
from scripts.office_alarm import rc_check

NOW = datetime(2026, 11, 9, 1, 0, tzinfo=timezone.utc)


class FakeNtfy:
    configured = True

    def __init__(self, ok=True):
        self.ok = ok
        self.sent = []

    async def send(self, text, urgency):
        self.sent.append((text, urgency))
        return self.ok


class World:
    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.now = NOW
        self.ntfy = FakeNtfy()
        self.env = ""

    def beat(self, status="alive", fails=0, age=0):
        """The beat the laptop writes `age` minutes before the next run."""
        self.pending = (status, fails, age)

    async def run(self, minutes=0, **kw):
        self.now += timedelta(minutes=minutes)
        if getattr(self, "pending", None):
            status, fails, age = self.pending
            at = self.now - timedelta(minutes=age)
            save_beat(self.tmp / "rc_heartbeat.json", Beat("PRIVATE", at, status, fails, at - timedelta(minutes=3)))
            self.pending = None
        return await rc_check(state_path=self.tmp / "office_rccheck.json", beat_path=self.tmp / "rc_heartbeat.json",
                              setting_path=self.tmp / "rc_keepwarm.json", env_switch=self.env, now=self.now,
                              channel=self.ntfy, alerts_path=self.tmp / "office_alerts.json", **kw)


async def test_two_failed_restarts_push_once_an_hour_then_back_to_normal(tmp_path):
    w = World(tmp_path)
    w.beat("failed", 1)
    assert "problems: none" in await w.run()
    w.beat("failed", 2)
    out = await w.run(5)
    assert "problems: rc_failed:PRIVATE; " in out and "push: sent" in out
    assert w.ntfy.sent[-1][1] is Urgency.URGENT and "PRIVATE's Remote Control session" in w.ntfy.sent[-1][0]
    w.beat("failed", 3)
    await w.run(5)
    assert len(w.ntfy.sent) == 1  # not again inside the hour
    w.beat("failed", 9)
    await w.run(60)
    assert len(w.ntfy.sent) == 2  # an hour later, again
    w.beat("alive")
    out = await w.run(5)
    assert "back to normal: rc_failed:PRIVATE" in out and w.ntfy.sent[-1][0].startswith("Back to normal")


async def test_a_beat_that_stopped_is_pushed_but_not_urgent(tmp_path):
    w = World(tmp_path)
    w.beat("alive", age=6)
    out = await w.run()
    assert "rc_stale:PRIVATE" in out and w.ntfy.sent[0][1] is Urgency.NORMAL
    assert "hasn't run for 6 minutes" in w.ntfy.sent[0][0]


async def test_no_heartbeat_is_unknown_and_pushes_nothing(tmp_path):
    w = World(tmp_path)
    out = await w.run()
    assert "rc check: rc unknown; problems: none" in out and w.ntfy.sent == []


async def test_keep_warm_off_tells_nothing_and_clears_quietly_what_was_told(tmp_path):
    w = World(tmp_path)
    w.beat("failed", 2)
    await w.run()
    assert len(w.ntfy.sent) == 1
    save_setting(tmp_path / "rc_keepwarm.json", False)
    w.beat("off", age=20)
    out = await w.run(5)
    assert "problems: none" in out  # an old beat while off is no problem
    w.env = "off"
    out = await w.run(5)
    assert "problems: none" in out


async def test_office_alerts_off_silences_it(tmp_path):
    w = World(tmp_path)
    (tmp_path / "office_alerts.json").write_text(json.dumps(fresh_state("off")))
    w.beat("failed", 2)
    await w.run()
    assert w.ntfy.sent == []


async def test_a_push_that_didnt_go_is_tried_again_next_run(tmp_path):
    w = World(tmp_path)
    w.ntfy.ok = False
    w.beat("failed", 2)
    assert "push: skipped" in await w.run()
    w.ntfy.ok = True
    w.beat("failed", 3)
    assert "push: sent" in await w.run(5)


def test_the_outside_copy_on_private_checks_its_own_session(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(office_alarm, "load_env_file", lambda path: None)
    monkeypatch.delenv("ARVEX_NTFY_TOPIC", raising=False)
    monkeypatch.delenv("ARVEX_RC_KEEPWARM", raising=False)

    async def no_wait(_):
        pass

    real = office_alarm.run_once
    monkeypatch.setattr(office_alarm, "run_once", lambda **kw: real(**kw, sleep=no_wait))
    now = datetime.now(timezone.utc)
    save_beat(tmp_path / "rc_heartbeat.json", Beat("PRIVATE", now, "failed", 2, now))
    assert office_alarm.main(["--outside", "127.0.0.1:1", "--data-dir", str(tmp_path)]) == 0
    assert "rc check: problems: rc_failed:PRIVATE" in capsys.readouterr().out


async def test_dry_run_saves_and_sends_nothing(tmp_path):
    w = World(tmp_path)
    w.beat("failed", 2)
    out = await w.run(dry_run=True)
    assert "would send" in out and w.ntfy.sent == [] and not (tmp_path / "office_rccheck.json").exists()
