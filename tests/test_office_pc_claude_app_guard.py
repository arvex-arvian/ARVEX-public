"""Claude app guard (#1514): start the app when it is closed, say so once, never close a running app. No real app."""

import importlib.util
import pathlib
import subprocess

import pytest

spec = importlib.util.spec_from_file_location(
    "claude_app_guard", pathlib.Path(__file__).parents[1] / "scripts" / "office-pc" / "claude_app_guard.py")
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)

NOW = 1_800_000_000.0


def run(state, now, up, tmp_path, log_line_age=60):
    pushed, logged, started = [], [], []
    rc = tmp_path / "remote-control.log"
    stamp = guard.datetime.fromtimestamp(now - log_line_age).strftime("%Y-%m-%d %H:%M:%S")
    rc.write_text(f"not a dated line\n{stamp}.123 [info] summary\n", encoding="utf-8")
    result = guard.check(lambda title, msg: pushed.append(title), logged.append, state, now=now,
                         running=lambda: up, start=lambda: started.append(now), rc_log=rc,
                         off_file=tmp_path / "claude-app-off")
    return result, pushed, started


def test_the_off_file_keeps_a_closed_app_closed_and_quiet(tmp_path):
    (tmp_path / "claude-app-off").write_text("", encoding="utf-8")
    state = {"claude_app": {"told_down": True}}
    result, pushed, started = run(state, NOW, False, tmp_path)
    assert (result, pushed, started) == ("off", [], []) and "claude_app" not in state


def test_a_running_app_is_left_alone(tmp_path):
    result, pushed, started = run({}, NOW, True, tmp_path)
    assert (result, pushed, started) == ("ok", [], [])


def test_a_closed_app_is_started_with_one_push(tmp_path):
    state = {}
    result, pushed, started = run(state, NOW, False, tmp_path)
    assert result == "started" and started == [NOW] and pushed == ["ARVEX: Claude app restarted"]
    result, pushed, started = run(state, NOW + 600, False, tmp_path)
    assert result == "down" and started == [NOW + 600] and pushed == []


def test_still_down_after_15_minutes_pushes_again_once(tmp_path):
    state = {}
    run(state, NOW, False, tmp_path)
    _, pushed, _ = run(state, NOW + 1200, False, tmp_path)
    assert pushed == ["ARVEX: Claude app is still down"]


def test_gives_up_after_three_starts_in_an_hour(tmp_path):
    state = {}
    for i in range(3):
        run(state, NOW + i * 600, False, tmp_path)
    result, pushed, started = run(state, NOW + 1800, False, tmp_path)
    assert result == "gave-up" and started == [] and pushed == ["ARVEX: Claude app is down"]
    result, pushed, _ = run(state, NOW + 2400, False, tmp_path)
    assert result == "gave-up" and pushed == []


def test_back_to_normal_is_said_once_and_state_is_cleared(tmp_path):
    state = {}
    run(state, NOW, False, tmp_path)
    result, pushed, _ = run(state, NOW + 600, True, tmp_path)
    assert result == "ok" and pushed == ["ARVEX: Claude app is back"]
    _, pushed, _ = run(state, NOW + 1200, True, tmp_path)
    assert pushed == []


def test_a_silent_remote_control_log_pushes_once_and_never_restarts(tmp_path):
    state = {"claude_app": {"last_run": NOW - 600}}  # ran 10 minutes ago: no gap (#1539)
    result, pushed, started = run(state, NOW, True, tmp_path, log_line_age=80 * 60)
    assert result == "quiet" and pushed == ["ARVEX: Claude app looks stuck"] and started == []
    _, pushed, _ = run(state, NOW + 600, True, tmp_path, log_line_age=90 * 60)
    assert pushed == []


def test_a_missing_log_is_not_an_alarm(tmp_path):
    assert guard.log_age(tmp_path / "nope.log", NOW) is None
    result = guard.check(lambda *a: None, lambda *a: None, {}, now=NOW, running=lambda: True,
                         start=lambda: None, rc_log=tmp_path / "nope.log", off_file=tmp_path / "claude-app-off")
    assert result == "ok"


def test_a_second_close_in_the_same_hour_pushes_again_and_says_back(tmp_path):
    state = {}
    run(state, NOW, False, tmp_path)
    run(state, NOW + 600, True, tmp_path)
    result, pushed, started = run(state, NOW + 1800, False, tmp_path)
    assert result == "started" and started == [NOW + 1800] and pushed == ["ARVEX: Claude app restarted"]
    _, pushed, _ = run(state, NOW + 2400, True, tmp_path)
    assert pushed == ["ARVEX: Claude app is back"]


def test_back_is_said_after_a_gave_up_episode(tmp_path):
    state = {"claude_app": {"down_since": NOW, "starts": [NOW, NOW + 600, NOW + 1200], "told_gave_up": True}}
    result, pushed, _ = run(state, NOW + 1800, True, tmp_path)
    assert result == "ok" and pushed == ["ARVEX: Claude app is back"]


def test_a_failed_running_check_neither_starts_nor_pushes(tmp_path):
    def broken():
        raise RuntimeError("powershell failed")
    pushed, started = [], []
    with pytest.raises(RuntimeError):
        guard.check(lambda title, msg: pushed.append(title), lambda *a: None, {}, now=NOW, running=broken,
                    start=lambda: started.append(NOW), rc_log=tmp_path / "nope.log",
                    off_file=tmp_path / "claude-app-off")
    assert pushed == [] and started == []


@pytest.mark.parametrize(("code", "out"), [(1, ""), (1, "1\n"), (0, ""), (0, "\n")])
def test_app_running_raises_when_powershell_fails_or_prints_no_count(monkeypatch, code, out):
    monkeypatch.setattr(guard.subprocess, "run", lambda a, **k: subprocess.CompletedProcess(a, code, out, ""))
    with pytest.raises((RuntimeError, ValueError)):
        guard.app_running()


def test_app_running_reads_the_count(monkeypatch):
    monkeypatch.setattr(guard.subprocess, "run", lambda a, **k: subprocess.CompletedProcess(a, 0, "2\n", ""))
    assert guard.app_running() is True
    monkeypatch.setattr(guard.subprocess, "run", lambda a, **k: subprocess.CompletedProcess(a, 0, "0\n", ""))
    assert guard.app_running() is False


# --- #1539: after sleep or a reboot an old log line is not a stuck app ---------------------------------------------
def test_after_a_gap_an_old_log_line_is_not_called_stuck(tmp_path):
    state = {"claude_app": {"last_run": NOW - 3 * 3600}}  # the laptop slept for 3 hours
    result, pushed, started = run(state, NOW, True, tmp_path, log_line_age=3 * 3600)
    assert (result, pushed, started) == ("ok", [], [])


def test_real_silence_with_no_gap_still_pushes_once(tmp_path):
    state = {"claude_app": {"last_run": NOW - 600}}
    for i in range(7):  # every 10 minutes, the last log line 10 to 70 minutes old
        result, pushed, _ = run(state, NOW + i * 600, True, tmp_path, log_line_age=600 + i * 600)
        assert (result, pushed) == ("ok", []), i
    result, pushed, _ = run(state, NOW + 7 * 600, True, tmp_path, log_line_age=80 * 60)
    assert result == "quiet" and pushed == ["ARVEX: Claude app looks stuck"]
    _, pushed, _ = run(state, NOW + 8 * 600, True, tmp_path, log_line_age=90 * 60)
    assert pushed == []


def test_after_a_gap_the_quiet_alarm_still_fires_80_minutes_later(tmp_path):
    state = {"claude_app": {"last_run": NOW - 3 * 3600}}
    stamp = NOW - 3 * 3600  # the app never writes again
    for i in range(8):  # 0 to 70 minutes after the gap: still inside the 75
        now = NOW + i * 600
        result, pushed, _ = run(state, now, True, tmp_path, log_line_age=now - stamp)
        assert (result, pushed) == ("ok", []), i
    now = NOW + 80 * 60
    result, pushed, _ = run(state, now, True, tmp_path, log_line_age=now - stamp)
    assert result == "quiet" and pushed == ["ARVEX: Claude app looks stuck"]


def test_a_run_exactly_at_the_gap_does_not_restart_the_clock(tmp_path):
    state = {"claude_app": {"last_run": NOW - guard.GAP}}
    result, pushed, _ = run(state, NOW, True, tmp_path, log_line_age=80 * 60)
    assert result == "quiet" and pushed == ["ARVEX: Claude app looks stuck"]


def test_a_gap_after_the_app_was_restarted_also_restarts_the_clock(tmp_path):
    state = {}
    run(state, NOW, False, tmp_path)  # closed, started, then the laptop slept for 2 hours
    result, pushed, _ = run(state, NOW + 2 * 3600, True, tmp_path, log_line_age=2 * 3600)
    assert result == "ok" and pushed == ["ARVEX: Claude app is back"]
    assert state["claude_app"]["last_run"] == NOW + 2 * 3600


def test_a_stuck_app_stays_stuck_through_a_sleep(tmp_path):  # review of #2380: no false "back" after a gap
    state = {"claude_app": {"last_run": NOW - 600}}
    stamp = NOW - 80 * 60  # the app never writes again
    result, pushed, _ = run(state, NOW, True, tmp_path, log_line_age=NOW - stamp)
    assert (result, pushed) == ("quiet", ["ARVEX: Claude app looks stuck"])
    now = NOW + 2 * 3600  # the laptop slept for 2 hours
    result, pushed, _ = run(state, now, True, tmp_path, log_line_age=now - stamp)
    assert (result, pushed) == ("quiet", [])
    assert state["claude_app"]["told_quiet"] is True  # the health row and the red ticket stay red
    _, pushed, _ = run(state, now + 600, True, tmp_path, log_line_age=60)  # it writes again
    assert pushed == ["ARVEX: Claude app is back"]


def test_one_skipped_round_does_not_restart_the_clock(tmp_path):
    state = {"claude_app": {"last_run": NOW - 20 * 60 - 5}}  # one round skipped, the next a few seconds late
    result, pushed, _ = run(state, NOW, True, tmp_path, log_line_age=80 * 60)
    assert result == "quiet" and pushed == ["ARVEX: Claude app looks stuck"]


def test_with_no_saved_run_an_old_log_line_is_not_called_stuck(tmp_path):  # first run after deploy or the off file
    state = {}
    stamp = NOW - 5 * 3600  # the app never writes again
    for i in range(8):  # every 10 minutes: 0 to 70 minutes after the first run
        now = NOW + i * 600
        result, pushed, _ = run(state, now, True, tmp_path, log_line_age=now - stamp)
        assert (result, pushed) == ("ok", []), i
    now = NOW + 80 * 60
    result, pushed, _ = run(state, now, True, tmp_path, log_line_age=now - stamp)
    assert result == "quiet" and pushed == ["ARVEX: Claude app looks stuck"]


def test_an_app_opened_after_a_long_close_is_not_called_stuck_at_once(tmp_path):
    state = {"claude_app": {"last_run": NOW - 600, "down_since": NOW - 5 * 3600, "told_down": True,
                            "told_gave_up": True, "starts": [NOW - 1800, NOW - 1200, NOW - 600]}}
    result, pushed, _ = run(state, NOW, True, tmp_path, log_line_age=5 * 3600)  # opened by hand, no new line yet
    assert (result, pushed) == ("ok", ["ARVEX: Claude app is back"])
    _, pushed, _ = run(state, NOW + 600, True, tmp_path, log_line_age=5 * 3600 + 600)
    assert pushed == []
