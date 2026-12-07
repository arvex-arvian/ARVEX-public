"""The Mouse Without Borders watchdog (#1942) with fake ops and a fake clock: nothing is started, stopped or sent."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from scripts import mwb_ops as o
from scripts import mwb_watchdog as w
from scripts.mwb_watchdog import Config, Ops, Setup, load_config, run_once

NOW = datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc)
LAN, TAIL = "192.0.2.10", "100.64.0.9"
CONFIG = Config("mwb.exe", (("lan", LAN), ("tailnet", TAIL)))


class Fake:
    def __init__(self, running=True, answers=(LAN, TAIL), start_ok=True):
        self.running, self.answers, self.start_ok = running, set(answers), start_ok
        self.calls = []

    def ops(self):
        return Ops(lambda: self.running, self._start, lambda: self.calls.append("stop"), lambda a: a in self.answers)

    def _start(self):
        self.calls.append("start")
        return self.start_ok


def go(fake, tmp_path, now=NOW, **kw):
    return run_once(pc="PRIVATE", data=tmp_path, config=kw.pop("config", CONFIG), ops=fake.ops(), now=now,
                    dry_run=kw.pop("dry_run", False), **kw)


def log_lines(tmp_path):
    return [json.loads(x) for x in (tmp_path / w.LOG_NAME).read_text().splitlines()]


def test_healthy_does_nothing(tmp_path):
    f = Fake()
    assert "ok" in go(f, tmp_path)
    assert f.calls == [] and not (tmp_path / w.LOG_NAME).exists()


def test_not_running_is_started_and_logged(tmp_path):
    f = Fake(running=False)
    go(f, tmp_path)
    assert f.calls == ["start"]
    assert log_lines(tmp_path)[0]["reason"] == "not-running"


def test_peer_unreachable_restarts_once(tmp_path):
    f = Fake(answers=())
    go(f, tmp_path)
    assert f.calls == ["stop", "start"]
    assert log_lines(tmp_path)[0]["reason"] == "peer-unreachable"
    go(f, tmp_path, now=NOW + timedelta(minutes=1))  # still down: not restarted again so soon
    assert f.calls == ["stop", "start"]
    go(f, tmp_path, now=NOW + w.RESTART_GAP)
    assert f.calls == ["stop", "start", "stop", "start"]


def test_absent_peer_backs_off_then_resets(tmp_path):
    f = Fake(answers=())
    t = NOW
    gaps = []
    for _ in range(4):
        go(f, tmp_path, now=t)
        gaps.append(w.RESTART_GAP * 2 ** len(gaps))  # 10, 20, 40, 80 min
        go(f, tmp_path, now=t + gaps[-1] - timedelta(minutes=1))  # one minute too early: nothing
        t += gaps[-1]
    assert f.calls.count("start") == 4
    f.answers = {LAN}
    go(f, tmp_path, now=t)  # peer is back: the streak resets
    f.answers = set()
    go(f, tmp_path, now=t + w.RESTART_GAP)
    assert f.calls.count("start") == 5


def test_hung_tasklist_leaves_mwb_alone(tmp_path):
    def boom():
        raise w.subprocess.TimeoutExpired("tasklist", 15)
    f = Fake()
    ops = f.ops()
    ops.running = boom
    out = run_once(pc="PRIVATE", data=tmp_path, config=CONFIG, ops=ops, now=NOW, dry_run=False)
    assert "left alone" in out and f.calls == [] and not (tmp_path / w.LOG_NAME).exists()


def test_failed_stop_does_not_start_a_second_copy(tmp_path):
    def boom():
        raise OSError("no taskkill")
    f = Fake(answers=())
    ops = f.ops()
    ops.stop = boom
    out = run_once(pc="PRIVATE", data=tmp_path, config=CONFIG, ops=ops, now=NOW, dry_run=False)
    assert "left alone" in out and f.calls == []


def test_clock_stepped_back_still_counts_last_restart(tmp_path):
    f = Fake(answers=())
    go(f, tmp_path, now=NOW)
    go(f, tmp_path, now=NOW - timedelta(minutes=30))
    assert f.calls == ["stop", "start"]


def test_broken_state_falls_back_to_backup(tmp_path):
    f = Fake(answers=())
    go(f, tmp_path, now=NOW)
    go(f, tmp_path, now=NOW + timedelta(hours=1))  # second save leaves the first state as .bak
    (tmp_path / w.STATE_NAME).write_text("{nope")
    assert w._read_json(tmp_path / w.STATE_NAME).get("restarts")


def test_main_wrong_pc_exits_2(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("COMPUTERNAME", "SOMEONE")
    assert w.main(["--data-dir", str(tmp_path)]) == 2
    assert "can't run" in capsys.readouterr().out


def test_ntfy_push_times_out_quietly(monkeypatch):
    import asyncio

    class Slow:
        configured = True

        async def send(self, text, urgency):
            await asyncio.sleep(60)

    import scripts.office_alarm_push as oap
    monkeypatch.setattr(oap, "_ntfy", lambda: Slow())
    monkeypatch.setattr(o, "NTFY_TIMEOUT", 0.01)
    assert o.ntfy_push("x") is False


def test_start_detaches_from_the_task(monkeypatch):
    seen = {}
    monkeypatch.setattr(o.subprocess, "Popen", lambda cmd, **kw: seen.update(kw))
    assert o.windows_ops("mwb.exe").start() is True
    assert seen["creationflags"] == o.DETACH_FLAGS


def test_start_retries_without_breakaway_when_job_forbids_it(monkeypatch):
    monkeypatch.setattr(o, "DETACH_FLAGS", 0x10)
    monkeypatch.setattr(o, "NO_BREAKAWAY_FLAGS", 0x00)
    tried = []

    def popen(cmd, **kw):
        tried.append(kw["creationflags"])
        if kw["creationflags"] == 0x10:
            raise PermissionError("access denied")

    monkeypatch.setattr(o.subprocess, "Popen", popen)
    assert o.windows_ops("mwb.exe").start() is True
    assert tried == [0x10, 0x00]


def test_start_false_when_every_launch_fails(monkeypatch):
    def popen(cmd, **kw):
        raise FileNotFoundError("nope")

    monkeypatch.setattr(o.subprocess, "Popen", popen)
    assert o.windows_ops("mwb.exe").start() is False


def test_tailnet_alone_counts_as_reachable(tmp_path):
    f = Fake(answers=(TAIL,))
    go(f, tmp_path)
    assert f.calls == []


def test_no_peer_configured_is_not_a_failure(tmp_path):
    f = Fake(answers=())
    go(f, tmp_path, config=Config("mwb.exe", ()))
    assert f.calls == []


def test_dry_run_changes_nothing(tmp_path):
    f = Fake(running=False)
    assert "dry run" in go(f, tmp_path, dry_run=True)
    assert f.calls == [] and list(tmp_path.iterdir()) == []


def test_failed_start_is_logged_not_raised(tmp_path):
    f = Fake(running=False, start_ok=False)
    assert "did not start" in go(f, tmp_path)
    assert log_lines(tmp_path)[0]["started"] is False


def test_more_than_three_an_hour_pushes_once(tmp_path):
    sent = []
    f = Fake(running=False)
    for i in range(6):
        go(f, tmp_path, now=NOW + timedelta(minutes=i), push=lambda t: sent.append(t) or True)
    assert len(sent) == 1 and "4 times" in sent[0]


def test_failed_push_is_tried_again_next_restart(tmp_path):
    results = iter([False, True])
    sent = []
    f = Fake(running=False)
    for i in range(6):
        go(f, tmp_path, now=NOW + timedelta(minutes=i), push=lambda t: sent.append(t) or next(results, True))
    assert len(sent) == 2


def test_old_restarts_do_not_count(tmp_path):
    sent = []
    f = Fake(running=False)
    for i in range(4):
        go(f, tmp_path, now=NOW + timedelta(hours=2 * i), push=lambda t: sent.append(t) or True)
    assert sent == []


def test_no_address_reaches_log_state_or_output(tmp_path):
    out = go(Fake(answers=()), tmp_path)
    blob = out + (tmp_path / w.LOG_NAME).read_text() + (tmp_path / w.STATE_NAME).read_text()
    assert LAN not in blob and TAIL not in blob


def test_corrupt_state_is_ignored(tmp_path):
    (tmp_path / w.STATE_NAME).write_text("{nope")
    f = Fake(running=False)
    go(f, tmp_path)
    assert f.calls == ["start"]


def test_config_loads_lan_first(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"exe": "x.exe", "peer_tailnet": TAIL, "peer_lan": LAN}))
    assert load_config(p).peers == (("lan", LAN), ("tailnet", TAIL))


@pytest.mark.parametrize("text", ["", "[]", "{}", '{"exe": ""}'])
def test_bad_config_says_so_without_content(tmp_path, text):
    p = tmp_path / "c.json"
    p.write_text(text)
    with pytest.raises(Setup):
        load_config(p)
