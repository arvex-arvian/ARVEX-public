"""Light and full mode without waiting (#2289, PR 2b): drain/undrain start gentle_runner.py detached and return at
once, and start nothing while a drain is live or the Docker guard holds the runners. A fake launcher, no processes."""

import importlib
import importlib.util
import json
import pathlib
import subprocess
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

OFFICE = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"
spec = importlib.util.spec_from_file_location("runner_mode_async", OFFICE / "runner_mode_async.py")
ram = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ram)
gr = importlib.import_module("gentle_runner")  # the real one, next to the helper (on sys.path through it)

NOW = 1_800_000_000.0  # Friday 15 Jan 2027, 7pm Melbourne: outside work hours
NAMES = ["DILSHAN-2", "DILSHAN-3"]


class Launcher:
    """Popen's stand-in. The process it gives back fails the test if anyone waits for it."""

    def __init__(self, refuse=0):
        self.calls, self.refuse = [], refuse

    def __call__(self, cmd, **kw):
        self.calls.append((cmd, kw))
        if len(self.calls) <= self.refuse:
            raise OSError("access denied")
        return self

    def wait(self, *a, **k):
        raise AssertionError("the round waited for the drain")

    communicate = poll = wait


@pytest.fixture
def mode_file(tmp_path):
    return tmp_path / "light_mode_state.json"


def start(tmp_path, mode_file, what="full", launcher=None, may_run=lambda: (True, ""), names=NAMES):
    launcher = launcher or Launcher()
    started = getattr(ram, "undrain" if what == "full" else "drain")(
        names, spawn=launcher, now=NOW, state_path=mode_file, log_path=tmp_path / "mode.log", may_run=may_run)
    return started, launcher


def test_full_and_light_start_gentle_runner_detached_and_return_at_once(tmp_path, mode_file):
    started, launcher = start(tmp_path, mode_file, "full")
    assert started == NAMES and len(launcher.calls) == 1
    cmd, kw = launcher.calls[0]
    assert cmd[1:] == [str(OFFICE / "gentle_runner.py"), "full", "--capacity", "10", "--runners", "DILSHAN-2,DILSHAN-3"]
    assert kw["creationflags"] == ram.DETACHED | ram.BREAKAWAY and kw["stdin"] is subprocess.DEVNULL
    started, launcher = start(tmp_path, mode_file, "light", names=["DILSHAN-3"])
    assert started == ["DILSHAN-3"]
    assert launcher.calls[0][0][2:] == ["light", "--capacity", "3", "--runners", "DILSHAN-3"]
    assert (tmp_path / "mode.log").exists()  # the detached run's own output goes to its log


def test_a_live_drain_mark_starts_nothing(tmp_path, mode_file):
    mode_file.write_text(json.dumps({"draining": {"DILSHAN-2": NOW + 600}}), encoding="utf-8")
    started, launcher = start(tmp_path, mode_file, "light")
    assert started == [] and launcher.calls == []
    assert ram.held(NAMES, NOW, mode_file, lambda: (True, "")) == "DILSHAN-2 still draining"
    # a mark that has run out, or one for another runner, holds nothing
    mode_file.write_text(json.dumps({"draining": {"DILSHAN-2": NOW - 1}}), encoding="utf-8")
    assert start(tmp_path, mode_file, "light")[0] == NAMES
    mode_file.write_text(json.dumps({"draining": {"DILSHAN-2": NOW + 600}}), encoding="utf-8")
    assert start(tmp_path, mode_file, "light", names=["DILSHAN-3"])[0] == ["DILSHAN-3"]


def test_a_docker_guard_pause_is_never_undone(tmp_path, mode_file):
    paused = "docker guard paused (disk)"
    started, launcher = start(tmp_path, mode_file, "full", may_run=lambda: (False, paused))
    assert started == [] and launcher.calls == []
    assert ram.held(NAMES, NOW, mode_file, lambda: (False, paused)) == paused


@pytest.mark.parametrize("local, held", [
    ("2026-12-07T08:59", False), ("2026-12-07T09:00", True), ("2026-12-07T16:59", True), ("2026-12-07T17:00", False),
    ("2026-12-05T12:00", False),  # Saturday
])
def test_full_mode_is_never_started_in_weekday_work_hours_whoever_asks(tmp_path, mode_file, local, held):
    when = datetime.fromisoformat(local).replace(tzinfo=ZoneInfo("Australia/Melbourne")).timestamp()
    launcher = Launcher()
    started = ram.undrain(NAMES, spawn=launcher, now=when, state_path=mode_file, log_path=tmp_path / "m.log",
                          may_run=lambda: (True, ""))
    assert (started == [] and launcher.calls == []) is held
    if held:
        assert ram.held(NAMES, when, mode_file, lambda: (True, ""), "full") == "weekday 9-5: DILSHAN stays light"
    # light mode is always allowed: it is what work hours want
    assert ram.drain(NAMES, spawn=Launcher(), now=when, state_path=mode_file, log_path=tmp_path / "m.log",
                     may_run=lambda: (True, "")) == NAMES


def test_a_job_that_forbids_breakaway_still_gets_a_detached_start(tmp_path, mode_file, monkeypatch):
    monkeypatch.setattr(ram, "BREAKAWAY", 0x01000000)  # as on Windows, where Linux has no such flag
    started, launcher = start(tmp_path, mode_file, launcher=Launcher(refuse=1))
    assert started == NAMES and [kw["creationflags"] for _, kw in launcher.calls] == [
        ram.DETACHED | 0x01000000, ram.DETACHED]


def test_a_start_windows_refuses_raises_for_the_caller_to_log(tmp_path, mode_file, monkeypatch):
    monkeypatch.setattr(ram, "BREAKAWAY", 0x01000000)
    with pytest.raises(OSError):
        start(tmp_path, mode_file, launcher=Launcher(refuse=2))


def test_nothing_to_change_starts_nothing(tmp_path, mode_file):
    assert start(tmp_path, mode_file, names=[])[0] == []
    assert ram.start("status", NAMES, spawn=Launcher(), now=NOW, state_path=mode_file, may_run=lambda: (True, "")) == []


def test_the_mode_before_is_read_from_gentle_runners_state(mode_file):
    assert ram.current_mode(mode_file) is None  # never ran
    mode_file.write_text(json.dumps({"mode": "full"}), encoding="utf-8")
    assert ram.current_mode(mode_file) == "full"
    mode_file.write_text("{broken", encoding="utf-8")
    assert ram.current_mode(mode_file) is None and mode_file.read_text(encoding="utf-8") == "{broken"  # left as it is


def test_gentle_runner_re_exports_the_helpers():
    # delivery_lead.runner_drain finds them there with getattr, so the battery guard gets them with no change
    assert gr.drain.__module__ == gr.undrain.__module__ == "runner_mode_async"
