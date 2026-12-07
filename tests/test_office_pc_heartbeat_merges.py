"""Heartbeat merge watch (#2353): PRIVATE pushes when nothing merges while PRs are open, not only when DILSHAN's
guard stops. No network: the beat is a string and the clock is passed in."""

import datetime as dt
import importlib.util
import json
import pathlib
import sys
import time

OFFICE = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"
sys.path.insert(0, str(OFFICE))

import heartbeat_merges as hm  # noqa: E402
import stall_rules as sr  # noqa: E402

spec = importlib.util.spec_from_file_location("heartbeat", OFFICE / "heartbeat.py")
hb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hb)

M = 60
NOON = time.mktime((2026, 12, 3, 12, 0, 0, 0, 0, -1))  # PC clock, in any timezone


def beat(now, merged_ago=None, open_prs=3, alerts="all"):
    data = {"epoch": int(now - 5 * M), "at": "x", "open": open_prs, "alerts": alerts}
    if merged_ago is not None:
        data["merged"] = int(now - merged_ago)
    return json.dumps(data)


class Watch:
    def __init__(self):
        self.state, self.pushes, self.notes, self.ok = {}, [], [], True

    def push(self, title, msg):
        if self.ok:
            self.pushes.append((title, msg))
        return self.ok

    def run(self, text, now):
        return hm.check(text, self.state, now, "DILSHAN", self.push, self.notes.append, hb.LATE)


def test_an_old_merge_with_open_prs_pushes_once_per_stall():
    w = Watch()
    assert w.run(beat(NOON, 44 * M), NOON) is False
    assert w.run(beat(NOON + M, 46 * M), NOON + M) is True
    title, msg = w.pushes[0]
    assert title == "ARVEX: nothing merged on DILSHAN" and "46 minutes while 3 PRs are open" in msg
    assert w.run(beat(NOON + 3 * 3600, 3 * 3600 + 45 * M), NOON + 3 * 3600) is False  # the same merge: same stall
    assert any("pushed: ARVEX: nothing merged" in n for n in w.notes)


def test_it_resets_after_the_next_merge():
    w = Watch()
    w.run(beat(NOON, 50 * M), NOON)
    assert w.run(beat(NOON + 10 * M, 5 * M), NOON + 10 * M) is False  # merged: over
    assert w.state["merges"] == {}
    assert w.run(beat(NOON + 60 * M, 55 * M), NOON + 60 * M) is True and len(w.pushes) == 2


def test_no_open_pr_stays_quiet():
    w = Watch()
    assert w.run(beat(NOON, 5 * 3600, open_prs=0), NOON) is False and w.pushes == []


def test_no_merge_time_in_the_file_stays_quiet_and_does_not_crash():
    w = Watch()
    assert w.run(beat(NOON), NOON) is False
    assert w.run(json.dumps({"epoch": NOON, "at": "x"}), NOON) is False  # an older Delivery Lead's beat
    assert w.run(json.dumps({"epoch": NOON, "merged": "yesterday", "open": 2}), NOON) is False
    assert w.run(None, NOON) is False and w.run("<html>Bad Gateway</html>", NOON) is False
    assert w.run("[1, 2]", NOON) is False and w.pushes == []


def test_a_stale_beat_is_the_silent_alarms_business():
    w = Watch()
    stale = json.dumps({"epoch": int(NOON - 40 * M), "merged": int(NOON - 5 * 3600), "open": 4})
    assert w.run(stale, NOON) is False and w.pushes == []


def test_a_night_push_is_repeated_once_at_7am_and_not_when_it_cleared():
    three_am = time.mktime((2026, 12, 3, 3, 0, 0, 0, 0, -1))
    w = Watch()
    assert w.run(beat(three_am, 50 * M), three_am) is True  # the first push goes out at night
    assert w.run(beat(three_am + 3 * 3600, 230 * M), three_am + 3 * 3600) is False  # 6am
    assert w.run(beat(three_am + 4 * 3600, 290 * M), three_am + 4 * 3600) is True  # 7am
    assert w.run(beat(three_am + 5 * 3600, 350 * M), three_am + 5 * 3600) is False and len(w.pushes) == 2
    w = Watch()
    w.run(beat(three_am, 50 * M), three_am)
    w.run(beat(three_am + 3600, 10 * M), three_am + 3600)  # merged at 3:50am
    assert w.run(beat(three_am + 4 * 3600, 20 * M), three_am + 4 * 3600) is False and len(w.pushes) == 1


def test_office_alerts_off_on_dilshan_silences_it():
    w = Watch()
    assert w.run(beat(NOON, 60 * M, alerts="off"), NOON) is False and w.pushes == []
    assert any("office alerts are off" in n for n in w.notes)
    w = Watch()
    assert w.run(beat(NOON, 60 * M, alerts="urgent"), NOON) is True  # urgent: still said


def test_a_failed_push_is_tried_again():
    w = Watch()
    w.ok = False
    assert w.run(beat(NOON, 60 * M), NOON) is False
    w.ok = True
    assert w.run(beat(NOON + 10 * M, 70 * M), NOON + 10 * M) is True


def test_the_round_end_beat_carries_the_last_merge_and_the_start_beat_keeps_it(tmp_path, monkeypatch):
    path = tmp_path / "heartbeat.json"
    alerts = tmp_path / "office_alerts.json"
    alerts.write_text('{"mode": "off"}', encoding="utf-8")
    monkeypatch.setattr(sr, "ALERTS_FILE", alerts)
    merged = dt.datetime.fromtimestamp(NOON - 3600, dt.timezone.utc).isoformat()
    hb.beat(path, NOON, state={"audited_until": merged, "audited_at": NOON - 30}, prs=[{}, {}])
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "epoch": int(NOON), "at": json.loads(path.read_text(encoding="utf-8"))["at"], "merged": int(NOON - 3600),
        "open": 2, "alerts": "off"}
    hb.beat(path, NOON + 600)  # the next round's start: no state yet
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["epoch"] == int(NOON + 600) and data["merged"] == int(NOON - 3600) and data["open"] == 2


def test_a_merge_audit_that_stopped_running_leaves_the_merge_time_out_of_the_beat(tmp_path):
    # #2355 review: an old `audited_until` from a skipped audit must not make PRIVATE say "nothing merged"
    path = tmp_path / "heartbeat.json"
    merged = dt.datetime.fromtimestamp(NOON - 3600, dt.timezone.utc).isoformat()
    hb.beat(path, NOON, state={"audited_until": merged, "audited_at": NOON - 21 * M}, prs=[{}, {}])
    data = json.loads(path.read_text(encoding="utf-8"))
    assert "merged" not in data and data["open"] == 2
    w = Watch()
    assert w.run(path.read_text(encoding="utf-8"), NOON) is False and w.pushes == []
    hb.beat(path, NOON, state={"audited_until": merged}, prs=[{}])  # an older Delivery Lead: no audited_at
    assert "merged" not in json.loads(path.read_text(encoding="utf-8"))


def test_the_beat_is_written_even_when_the_merge_facts_fail(tmp_path, monkeypatch):
    path = tmp_path / "heartbeat.json"
    monkeypatch.setattr(hm, "facts", lambda *a: 1 / 0)
    hb.beat(path, NOON, state={}, prs=[])
    assert json.loads(path.read_text(encoding="utf-8"))["epoch"] == int(NOON)


def test_a_merge_watch_that_raises_still_saves_the_watch_state(monkeypatch, tmp_path):
    state_path = tmp_path / "state.json"
    monkeypatch.setenv("ARVEX_NTFY_TOPIC", "abc_DEF-123")
    monkeypatch.setattr(hb, "fetch", lambda url: json.dumps({"epoch": int(NOON - 40 * M)}))  # a silent guard
    monkeypatch.setattr(hb.time, "time", lambda: NOON)
    monkeypatch.setattr(hb, "send", lambda topic, title, msg: None)
    monkeypatch.setattr(hm, "check", lambda *a: 1 / 0)
    monkeypatch.setattr(hb.sys, "argv", ["heartbeat.py", "watch", "--url", "u", "--name", "DILSHAN",
                                         "--state", str(state_path)])
    hb.main()
    assert json.loads(state_path.read_text(encoding="utf-8"))["told"] == NOON  # the silent push is not repeated
    assert "merge watch skipped: ZeroDivisionError" in (tmp_path / "state.log").read_text(encoding="utf-8")


def test_the_watch_pushes_both_from_main_and_logs_it(monkeypatch, tmp_path):
    state_path = tmp_path / "state.json"
    monkeypatch.setenv("ARVEX_NTFY_TOPIC", "abc_DEF-123")
    monkeypatch.setattr(hb, "fetch", lambda url: beat(NOON, 60 * M))
    monkeypatch.setattr(hb.time, "time", lambda: NOON)
    sent = []
    monkeypatch.setattr(hb, "send", lambda topic, title, msg: sent.append(title))
    monkeypatch.setattr(hb.sys, "argv", ["heartbeat.py", "watch", "--url", "u", "--name", "DILSHAN",
                                         "--state", str(state_path)])
    hb.main()
    assert sent == ["ARVEX: nothing merged on DILSHAN"]
    hb.main()
    assert len(sent) == 1  # saved in the watch's state: once per stall across runs
    assert "pushed: ARVEX: nothing merged" in (tmp_path / "state.log").read_text(encoding="utf-8")
