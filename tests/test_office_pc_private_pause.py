"""PRIVATE's pause (#1665): no new jobs while Dilshan uses it or memory is low. A fake runner and clock, no sleeps."""

import importlib.util
import pathlib
import sys

DIR = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"
spec = importlib.util.spec_from_file_location("private_pause", DIR / "private_pause.py")
pp = importlib.util.module_from_spec(spec)
sys.modules["private_pause"] = pp  # dataclasses look their module up by name
spec.loader.exec_module(pp)

NOW = 1_800_000_000.0
MIN = 60


class FakeWin:
    """PRIVATE's runner: after Ctrl+C it keeps running jobs for `busy` more looks, then exits."""

    def __init__(self, capacity=3, busy=2, ctrl_c_ok=True, start_ok=True):
        self.config = f"runner:\n  capacity: {capacity}\n  timeout: 2h\n"
        self.pid, self.next_pid, self.busy, self.draining = 100, 101, busy, False
        self.ctrl_c_ok, self.start_ok = ctrl_c_ok, start_ok
        self.calls = []

    def read_config(self, name):
        return self.config

    def write_config(self, name, text):
        self.calls.append("write")
        self.config = text

    def find_pid(self, name):
        return self.pid

    def ctrl_c(self, pid):
        self.calls.append("ctrl_c")
        self.draining = self.ctrl_c_ok
        return self.ctrl_c_ok

    def is_alive(self, pid):
        if self.draining and self.busy <= 0:
            self.pid, self.draining = None, False
        self.busy -= 1
        return self.pid == pid

    def start_task(self, name):
        self.calls.append("start")
        if self.start_ok:
            self.pid, self.next_pid = self.next_pid, self.next_pid + 1
        return self.start_ok

    def capacity(self):
        return pp.current_capacity(self.config)


class Office:
    def __init__(self, **win):
        self.win, self.st, self.log, self.t = FakeWin(**win), {}, [], NOW

    def minute(self, idle_s, free=6.0):
        """One controller round; `idle_s` is what the probe saw this minute (None: no reading)."""
        r = pp.Reading(idle_s, self.t, free)
        pp.tick(r, self.st, self.t, self.win, self.log.append, may_run=lambda log: (True, ""))
        self.t += MIN
        return self.st.get("mode", "running")


def test_input_2_minutes_ago_pauses_gently():
    o = Office()
    assert o.minute(2 * MIN) == "draining"
    assert o.win.calls == ["ctrl_c"] and o.st["reason"] == "in use"


def test_idle_20_minutes_with_6_gb_keeps_running():
    o = Office()
    assert o.minute(20 * MIN, free=6.0) == "running"
    assert o.win.calls == []


def test_idle_20_minutes_with_1_5_gb_pauses_for_low_memory():
    o = Office()
    assert o.minute(20 * MIN, free=1.5) == "draining"
    assert o.st["reason"] == "low memory" and pp.status_line(o.st).startswith("PRIVATE: paused (low memory) since ")


def test_in_use_wins_over_low_memory_as_the_reason():
    o = Office()
    o.minute(0, free=1.0)
    assert o.st["reason"] == "in use"


def test_resume_only_after_15_quiet_minutes_in_a_row():
    o = Office()
    o.minute(0)  # Dilshan sits down: drain
    idle = 0
    for _ in range(14):
        idle += MIN
        assert o.minute(idle) in ("draining", "paused")
    assert "start" not in o.win.calls
    assert o.minute(idle + MIN) == "running"  # 15 quiet minutes
    assert o.win.calls == ["ctrl_c", "start"] and o.win.capacity() == 3


def test_a_key_press_at_minute_10_starts_the_15_minutes_again():
    o = Office()
    o.minute(0)
    for m in range(1, 10):
        o.minute(m * MIN)
    o.minute(0)  # a key press at minute 10
    for m in range(1, 15):
        assert o.minute(m * MIN) == "paused", m
    assert o.minute(15 * MIN) == "running"
    assert o.win.calls.count("start") == 1


def test_low_memory_also_needs_15_minutes_with_enough_memory():
    o = Office()
    o.minute(60 * MIN, free=1.0)
    for m in range(1, 15):
        assert o.minute((60 + m) * MIN, free=4.0) != "running", m
    assert o.minute(75 * MIN, free=4.0) == "running"


def test_pausing_sends_ctrl_c_once_and_never_stops_or_kills_anything():
    o = Office(busy=30)  # jobs still running for 30 minutes
    for m in range(20):
        o.minute(m * 10)  # in use the whole time
    assert o.win.calls == ["ctrl_c"]
    assert o.st["mode"] == "draining" and o.win.pid == 100
    src = (DIR / "private_pause.py").read_text(encoding="utf-8").lower()
    for word in ("docker", "taskkill", "/end", ".kill(", "terminate"):
        assert word not in src.replace("docker guard", "").replace("`docker stop`", ""), word


def test_a_failed_ctrl_c_is_retried_and_nothing_is_forced():
    o = Office(ctrl_c_ok=False)
    assert o.minute(0) == "running"
    assert o.win.calls == ["ctrl_c"] and "Ctrl+C failed" in o.log[-1]
    o.win.ctrl_c_ok = True
    assert o.minute(10) == "draining"


def test_a_runner_restarted_by_something_else_while_paused_is_drained_again():
    o = Office(busy=0)
    o.minute(0)
    o.minute(30)
    assert o.st["mode"] == "paused" and o.win.pid is None
    o.win.pid = 200  # restart-on-failure brought it back
    o.minute(60)
    assert o.win.calls == ["ctrl_c", "ctrl_c"] and o.st["pid"] == 200


def test_unknown_activity_drops_to_2_logged_once():
    o = Office(busy=0)
    for _ in range(5):
        o.minute(None)
    assert sum("unknown" in line for line in o.log) == 1
    assert o.win.calls == ["write", "ctrl_c", "start"] and o.win.capacity() == 2
    assert o.st["mode"] == "running" and "2 jobs at once" in pp.status_line(o.st)


def test_activity_back_raises_to_3_at_the_next_restart_without_a_drain():
    o = Office(capacity=2)
    o.st["told_unknown"] = True
    assert o.minute(20 * MIN) == "running"
    assert o.win.calls == ["write"] and o.win.capacity() == 3


def test_unknown_reading_never_resumes_at_3():
    o = Office(busy=0)
    o.minute(0)
    for _ in range(20):
        o.minute(None)
    assert o.win.capacity() == 2 and o.st["mode"] == "running"


def test_resume_waits_while_the_docker_guard_holds_a_pause():
    o = Office(busy=0)
    o.minute(0)
    r = pp.Reading(30 * MIN, o.t + 30 * MIN, 6.0)
    pp.tick(r, o.st, o.t + 30 * MIN, o.win, o.log.append, may_run=lambda log: (False, "docker guard paused (disk)"))
    assert "start" not in o.win.calls and "docker guard paused" in o.log[-1]
