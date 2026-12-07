"""PRIVATE's runner watchdog (#2358): a runner that died while running, or after a reboot, comes back by itself.

On 3 Dec PRIVATE's runner was down for over 7 hours because private_pause.py only started it after its own pause.
The fake runner and clock from test_office_pc_private_pause.py, no Windows, no sleeps.
"""

import importlib
import json

import pytest

from tests.test_office_pc_private_pause import MIN, Office, pp

wd = importlib.import_module("private_watchdog")  # the copy private_pause.py imported (its folder is on the path)
STARTED = "runner was not running: started it (watchdog)"


@pytest.fixture(autouse=True)
def no_real_battery_file(tmp_path, monkeypatch):
    monkeypatch.setattr(wd, "BATTERY_STATE", tmp_path / "battery_guard_state.json")
    return tmp_path / "battery_guard_state.json"


def died():
    o = Office()
    o.win.pid = None  # the runner died while running: no Ctrl+C, no pause
    return o


def test_a_runner_that_died_while_running_is_started_within_a_minute():
    o = died()
    assert o.minute(20 * MIN) == "running"
    assert o.win.calls == ["start"] and o.win.pid == 101
    assert o.log == [STARTED]


def test_after_a_reboot_with_no_state_the_runner_is_started():
    o = Office(capacity=2)
    o.win.pid = None
    o.minute(None)  # nobody signed in after the reboot: no activity reading
    assert o.win.calls == ["start"] and o.win.capacity() == 2
    assert STARTED in o.log


def test_a_started_runner_resets_the_watchdog():
    o = died()
    o.minute(20 * MIN)
    o.minute(21 * MIN)  # it checked in: seen running
    assert "watchdog" not in o.st
    o.win.pid = None  # dies again a minute later: started at once, no 5-minute wait left over
    o.minute(22 * MIN)
    assert o.win.calls == ["start", "start"]


@pytest.mark.parametrize("idle_s, free, reason", [(0, 6.0, "in use"), (20 * MIN, 1.0, "low memory")])
def test_no_watchdog_start_while_paused_for_in_use_or_low_memory(idle_s, free, reason):
    o = died()
    for _ in range(10):
        assert o.minute(idle_s, free=free) == "paused"
    assert o.win.calls == [] and o.st["reason"] == reason
    assert not any("watchdog" in line for line in o.log)


def test_no_watchdog_start_while_the_runner_drains():
    o = Office(busy=30)
    o.minute(0)  # in use: Ctrl+C, the runner finishes its jobs
    o.win.find_pid = lambda name: None  # even with no runner found by name, a drain under way is left alone
    for _ in range(20):
        assert o.minute(None) == "draining"
    assert o.win.calls == ["ctrl_c"]


def test_no_watchdog_start_while_the_docker_guard_holds_a_pause():
    o = died()
    held = lambda log: (False, "docker guard paused (disk)")  # noqa: E731
    for m in range(10):
        pp.tick(pp.Reading(20 * MIN, o.t, 6.0), o.st, o.t + m * MIN, o.win, o.log.append, may_run=held)
    assert o.win.calls == []
    assert o.log == ["runner was not running: left stopped (docker guard paused (disk))"]  # once, not every minute
    o.t += 10 * MIN
    o.minute(20 * MIN)  # the pause ended
    assert o.win.calls == ["start"]


def test_no_watchdog_start_while_the_battery_guard_holds_private(no_real_battery_file):
    no_real_battery_file.write_text(json.dumps({"paused_by": "battery", "runners": ["PRIVATE"]}), encoding="utf-8")
    o = died()
    for _ in range(10):
        o.minute(20 * MIN)
    assert o.win.calls == [] and o.log == ["runner was not running: left stopped (battery guard paused (battery))"]
    no_real_battery_file.write_text(json.dumps({"paused_by": "battery", "runners": ["DILSHAN-2"]}), encoding="utf-8")
    o.minute(20 * MIN)  # it holds only the runners it names
    assert o.win.calls == ["start"]


def test_a_broken_battery_file_holds_nothing(no_real_battery_file):
    no_real_battery_file.write_text("{", encoding="utf-8")
    o = died()
    o.minute(20 * MIN)
    assert o.win.calls == ["start"]


def starts_by_minute(o, minutes):
    out = []
    for m in range(minutes):
        before = o.win.calls.count("start")
        o.minute(20 * MIN)
        o.win.pid = None  # whatever was started does not stay up
        if o.win.calls.count("start") > before:
            out.append(m)
    return out


def test_a_runner_that_will_not_stay_up_is_tried_every_5_minutes_then_every_30():
    o = died()
    assert starts_by_minute(o, 75) == [0, 5, 10, 40, 70]
    assert sum("watchdog gave up" in line for line in o.log) == 1
    assert o.log.index(next(x for x in o.log if "gave up" in x)) == 3  # said right after the third start failed


def test_a_task_windows_would_not_start_counts_as_a_failed_start():
    o = Office(start_ok=False)
    o.win.pid = None
    for _ in range(16):
        o.minute(20 * MIN)
    assert o.win.calls == ["start"] * 3
    assert "could not start its task (watchdog)" in o.log[0] and "watchdog gave up" in o.log[-1]


def test_after_giving_up_a_runner_that_comes_back_ends_the_30_minute_wait():
    o = died()
    starts_by_minute(o, 16)
    assert o.st["watchdog"]["gave_up"]
    o.win.pid = 300  # Dilshan typed "restart the runner" in the PRIVATE thread
    o.minute(20 * MIN)
    assert o.log[-1] == "runner is running again: watchdog back to every 5 minutes" and "watchdog" not in o.st


def test_the_watchdog_only_starts_and_never_stops_anything():
    src = (pp.HERE / "private_watchdog.py").read_text(encoding="utf-8").lower()
    for word in ("taskkill", "/end", ".kill(", "terminate", "ctrl_c", "subprocess"):
        assert word not in src, word
