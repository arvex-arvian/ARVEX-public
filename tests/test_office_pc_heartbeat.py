"""Heartbeat (#1516): the other laptop says so when the office guard goes silent. No network."""

import importlib.util
import json
import pathlib

spec = importlib.util.spec_from_file_location(
    "heartbeat", pathlib.Path(__file__).parents[1] / "scripts" / "office-pc" / "heartbeat.py")
hb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hb)

NOW = hb.time.mktime((2026, 11, 11, 15, 0, 0, 0, 0, -1))  # 3pm local, so day-time rules apply wherever this runs


def beat_text(age):
    return json.dumps({"epoch": int(NOW - age), "at": "x"})


def test_beat_writes_a_file_the_watcher_reads_as_fresh(tmp_path):
    path = tmp_path / "heartbeat.json"
    hb.beat(path, NOW)
    assert hb.judge(path.read_text(encoding="utf-8"), {}, NOW + 600, "DILSHAN") == (None, None)
    assert not (tmp_path / "heartbeat.tmp").exists()


def test_a_guard_silent_for_over_30_minutes_pushes_once_then_every_2_hours():
    state = {}
    title, msg = hb.judge(beat_text(31 * 60), state, NOW, "DILSHAN")
    assert title == "ARVEX: office guard on DILSHAN is silent" and "31 minutes" in msg
    assert hb.judge(beat_text(41 * 60), state, NOW + 600, "DILSHAN") == (None, None)
    title, _ = hb.judge(beat_text(151 * 60), state, NOW + 7200, "DILSHAN")
    assert title == "ARVEX: office guard on DILSHAN is silent"


def test_at_night_the_first_push_goes_out_but_repeats_wait_for_morning():
    two_am = hb.time.mktime((2026, 11, 12, 2, 0, 0, 0, 0, -1))
    state = {}
    title, _ = hb.judge(json.dumps({"epoch": two_am - 3600}), state, two_am, "DILSHAN")
    assert title == "ARVEX: office guard on DILSHAN is silent"
    assert hb.judge(json.dumps({"epoch": two_am - 3600}), state, two_am + 3 * 3600, "DILSHAN") == (None, None)
    title, _ = hb.judge(json.dumps({"epoch": two_am - 3600}), state, two_am + 6 * 3600, "DILSHAN")
    assert title == "ARVEX: office guard on DILSHAN is silent"


def test_two_failed_fetches_are_not_an_alarm_three_in_a_row_are():
    # 13 Nov 3:15pm: two slow replies under full office load pushed "can't be reached" while DILSHAN was fine
    state = {}
    assert hb.judge(None, state, NOW, "DILSHAN") == (None, None)
    assert hb.judge(None, state, NOW + 600, "DILSHAN") == (None, None)
    title, msg = hb.judge(None, state, NOW + 1200, "DILSHAN")
    assert title == "ARVEX: office guard on DILSHAN is silent" and "can't be reached" in msg


def test_the_fetch_waits_a_minute_for_a_busy_laptop(monkeypatch):
    waited = []

    def slow(url, timeout):
        waited.append(timeout)
        raise TimeoutError
    monkeypatch.setattr(hb.urllib.request, "urlopen", slow)
    assert hb.fetch("https://x/office/heartbeat.json") is None
    assert waited == [hb.FETCH_TIMEOUT] and hb.FETCH_TIMEOUT >= 60


def test_a_good_fetch_between_two_failed_ones_resets_the_count():
    state = {}
    hb.judge(None, state, NOW, "DILSHAN")
    hb.judge(beat_text(60), state, NOW + 600, "DILSHAN")
    assert hb.judge(None, state, NOW + 1200, "DILSHAN") == (None, None)


def test_back_is_said_once():
    state = {}
    hb.judge(beat_text(40 * 60), state, NOW, "DILSHAN")
    title, _ = hb.judge(beat_text(60), state, NOW + 600, "DILSHAN")
    assert title == "ARVEX: office guard on DILSHAN is back"
    assert hb.judge(beat_text(60), state, NOW + 1200, "DILSHAN") == (None, None)


def test_one_failed_fetch_after_a_silent_push_is_not_back():
    state = {}
    hb.judge(beat_text(40 * 60), state, NOW, "DILSHAN")
    assert hb.judge(None, state, NOW + 600, "DILSHAN") == (None, None)
    assert state["told"] == NOW
    # the second miss is the same alarm, inside its 2-hour repeat
    assert hb.judge(None, state, NOW + 1200, "DILSHAN") == (None, None)
    title, _ = hb.judge(beat_text(-1200), state, NOW + 1800, "DILSHAN")
    assert title == "ARVEX: office guard on DILSHAN is back"


def test_a_reply_cut_off_mid_way_counts_as_a_miss(monkeypatch):
    def cut_off(url, timeout):
        raise hb.http.client.IncompleteRead(b"")
    monkeypatch.setattr(hb.urllib.request, "urlopen", cut_off)
    assert hb.fetch("https://x/office/heartbeat.json") is None


def run_watch(monkeypatch, tmp_path, fetched, send_error=None, extra=()):
    state_path = tmp_path / "state.json"
    monkeypatch.setenv("ARVEX_NTFY_TOPIC", "abc_DEF-123")
    monkeypatch.setattr(hb, "fetch", lambda url: fetched)
    monkeypatch.setattr(hb.time, "time", lambda: NOW)
    sent = []

    def send(topic, title, msg):
        if send_error:
            raise send_error
        sent.append(title)
    monkeypatch.setattr(hb, "send", send)
    monkeypatch.setattr(hb.sys, "argv", ["heartbeat.py", "watch", "--url", "u", "--name", "DILSHAN",
                                         "--state", str(state_path), *extra])
    hb.main()
    return json.loads(state_path.read_text(encoding="utf-8")), sent


class FakeBatteryGuard:
    def __init__(self):
        self.calls = []

    def check(self, push, log, name):
        self.calls.append(name)
        self.push_ok = push("ARVEX office: battery", f"Plug in {name}: on battery, 40%.")


def test_self_name_runs_the_battery_guard_here_before_the_fetch(monkeypatch, tmp_path):
    fake = FakeBatteryGuard()
    monkeypatch.setitem(hb.sys.modules, "battery_guard", fake)
    _, sent = run_watch(monkeypatch, tmp_path, beat_text(60), extra=["--self-name", "PRIVATE"])
    assert fake.calls == ["PRIVATE"] and sent == ["ARVEX office: battery"] and fake.push_ok is True


def test_a_failed_battery_push_returns_false_and_the_watch_goes_on(monkeypatch, tmp_path):
    fake = FakeBatteryGuard()
    monkeypatch.setitem(hb.sys.modules, "battery_guard", fake)
    run_watch(monkeypatch, tmp_path, beat_text(60), OSError("offline"), extra=["--self-name", "PRIVATE"])
    assert fake.push_ok is False
    log = (tmp_path / "state.log").read_text(encoding="utf-8")
    assert "push failed (OSError): ARVEX office: battery" in log and "abc_DEF" not in log


def test_without_self_name_or_without_the_file_the_watch_still_runs(monkeypatch, tmp_path):
    fake = FakeBatteryGuard()
    monkeypatch.setitem(hb.sys.modules, "battery_guard", fake)
    run_watch(monkeypatch, tmp_path, beat_text(60))
    assert fake.calls == []
    monkeypatch.setitem(hb.sys.modules, "battery_guard", None)  # import raises ImportError
    state, sent = run_watch(monkeypatch, tmp_path, beat_text(60), extra=["--self-name", "PRIVATE"])
    assert sent == [] and "battery guard skipped" in (tmp_path / "state.log").read_text(encoding="utf-8")


def test_a_failed_back_push_is_tried_again_next_run(monkeypatch, tmp_path):
    (tmp_path / "state.json").write_text(json.dumps({"told": NOW - 3600, "misses": 0}), encoding="utf-8")
    state, _ = run_watch(monkeypatch, tmp_path, beat_text(60), hb.http.client.RemoteDisconnected("gone"))
    assert state["told"] == NOW - 3600
    assert "push failed (RemoteDisconnected)" in (tmp_path / "state.log").read_text(encoding="utf-8")
    state, sent = run_watch(monkeypatch, tmp_path, beat_text(60))
    assert sent == ["ARVEX: office guard on DILSHAN is back"] and "told" not in state


def test_a_failed_first_silent_push_is_tried_again_next_run(monkeypatch, tmp_path):
    state, _ = run_watch(monkeypatch, tmp_path, beat_text(40 * 60), OSError("offline"))
    assert "told" not in state
    _, sent = run_watch(monkeypatch, tmp_path, beat_text(40 * 60))
    assert sent == ["ARVEX: office guard on DILSHAN is silent"]


def test_a_broken_file_is_a_problem_not_a_crash():
    title, msg = hb.judge("<html>Bad Gateway</html>", {}, NOW, "DILSHAN")
    assert title and "can't be read" in msg


def test_the_topic_comes_from_an_env_file_and_a_missing_one_stops_the_run(tmp_path, monkeypatch):
    monkeypatch.delenv("ARVEX_NTFY_TOPIC", raising=False)
    env = tmp_path / ".env"
    env.write_text("OTHER=1\nARVEX_NTFY_TOPIC=abc_DEF-123\n", encoding="utf-8")
    assert hb.topic(str(env)) == "abc_DEF-123"
    env.write_text("OTHER=1\n", encoding="utf-8")
    try:
        hb.topic(str(env))
    except SystemExit as stop:
        assert "no ntfy topic" in str(stop)
    else:
        raise AssertionError("a missing topic must stop the run")


def test_every_push_that_goes_out_is_written_to_the_log(monkeypatch, tmp_path):
    _, sent = run_watch(monkeypatch, tmp_path, beat_text(40 * 60))
    assert sent == ["ARVEX: office guard on DILSHAN is silent"]
    assert "pushed: ARVEX: office guard on DILSHAN is silent" in (tmp_path / "state.log").read_text(encoding="utf-8")


def test_a_quiet_run_writes_no_log(monkeypatch, tmp_path):
    _, sent = run_watch(monkeypatch, tmp_path, beat_text(60))
    assert sent == [] and not (tmp_path / "state.log").exists()
