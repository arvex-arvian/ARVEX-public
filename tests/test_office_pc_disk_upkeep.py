"""Docker's daily upkeep (#1691): the safe prunes once a day, so Docker's disk file stops growing between low spells.

No real disk, Docker or phone; a fake clock."""

import importlib.util
import json
import pathlib
import sys

import pytest

OFFICE = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"


def load(name):
    spec = importlib.util.spec_from_file_location(name, OFFICE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


du = load("disk_upkeep")
dw = load("disk_watch")
NOW = 1_000_000
DAY, RETRY = du.EVERY, du.RETRY


@pytest.fixture(autouse=True)
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(du, "STATE", tmp_path / "upkeep.json")
    monkeypatch.setattr(dw, "STATE", tmp_path / "watch.json")
    monkeypatch.setattr(dw, "upkeep", du.daily)
    monkeypatch.setattr(du, "runners_may_run", lambda log: (True, ""))  # never the PC's real docker guard state


class Fake:
    def __init__(self, results=(True, True)):
        self.pushed, self.logs, self.ran, self.results = [], [], [], list(results)

    def push(self, title, msg):
        self.pushed.append((title, msg))

    def log(self, msg):
        self.logs.append(msg)

    def run(self, args):
        self.ran.append(args)
        return self.results[(len(self.ran) - 1) % len(self.results)]

    def daily(self, now):
        return du.daily(self.run, self.push, self.log, now)


def test_prunes_once_a_day_only_the_safe_prunes():
    f = Fake()
    assert f.daily(NOW) == "pruned"
    assert f.ran == du.PRUNES == dw.PRUNES  # build cache unused 3 days, dangling images: never volumes
    assert f.daily(NOW + DAY - 1) == ""
    assert len(f.ran) == 2
    assert f.daily(NOW + DAY) == "pruned"
    assert len(f.ran) == 4 and f.pushed == []


def test_the_watch_runs_it_with_plenty_of_room_where_it_used_to_do_nothing():
    f = Fake()
    assert dw.check(f.push, f.log, NOW, free=200, sizes=dict, run=f.run) == "ok"
    assert f.ran == du.PRUNES and f.pushed == []
    assert dw.check(f.push, f.log, NOW + 60, free=200, sizes=dict, run=f.run) == "ok"
    assert len(f.ran) == 2  # once a day, not every round


def test_it_still_runs_when_the_free_space_cannot_be_read(monkeypatch):
    monkeypatch.setattr(dw, "free_gb", lambda drive="C:\\": None)
    f = Fake()
    assert dw.check(f.push, f.log, NOW, sizes=dict, run=f.run) == ""
    assert f.ran == du.PRUNES
    assert "DISK WATCH could not read the free space" in f.logs


def test_a_failing_prune_retries_after_6_hours_and_pushes_once_per_spell():
    f = Fake(results=[False])
    assert f.daily(NOW) == "failed"
    assert len(f.pushed) == 1 and "0 of 2" in f.pushed[0][1]
    assert f.daily(NOW + RETRY - 1) == ""
    assert f.daily(NOW + RETRY) == "failed"
    assert len(f.pushed) == 1  # told once
    f.results = [True]
    assert f.daily(NOW + 2 * RETRY) == "pruned"
    f.results = [False]
    assert f.daily(NOW + 2 * RETRY + DAY) == "failed"
    assert len(f.pushed) == 2  # a new spell after one that worked


def test_one_step_failing_counts_as_failed():
    f = Fake(results=[True, False])
    assert f.daily(NOW) == "failed"
    assert len(f.ran) == 2 and "1 of 2" in f.pushed[0][1]


def test_a_state_that_cannot_be_saved_never_prunes(tmp_path, monkeypatch):
    monkeypatch.setattr(du, "STATE", tmp_path / "missing" / "upkeep.json")  # like a full disk: every save fails
    f = Fake()
    for i in range(3):
        assert f.daily(NOW + i * DAY) == "quiet"
    assert f.ran == [] and f.pushed == []
    assert sum("DISK UPKEEP could not save its state" in line for line in f.logs) == 3


@pytest.mark.parametrize("bad", ['{"next": "soon"}', '{"next": true}', "[]", "", "{cut"])
def test_a_broken_state_file_means_due_never_a_crash(bad):
    du.STATE.write_text(bad, encoding="utf-8")
    f = Fake()
    assert f.daily(NOW) == "pruned"
    assert json.loads(du.STATE.read_text(encoding="utf-8"))["next"] == NOW + DAY


def test_it_waits_while_the_docker_guard_has_the_office_paused(monkeypatch):
    monkeypatch.setattr(du, "runners_may_run", lambda log: (False, "docker guard paused (plan)"))
    f = Fake(results=[False])  # Docker stopped for a shrink: not a failed prune
    assert f.daily(NOW) == ""
    assert f.ran == [] and f.pushed == []
    assert "DISK UPKEEP waits: docker guard paused (plan)" in f.logs
    monkeypatch.setattr(du, "runners_may_run", lambda log: (True, ""))
    f.results = [True]
    assert f.daily(NOW + 60) == "pruned"  # the next round after the pause, not a day later


def test_a_missing_copy_of_disk_upkeep_leaves_the_disk_watch_working(monkeypatch):
    monkeypatch.setitem(sys.modules, "disk_upkeep", None)  # import fails, as when only disk_watch.py was copied
    watch = load("disk_watch")
    monkeypatch.setattr(watch, "STATE", du.STATE.with_name("watch2.json"))
    f = Fake()
    assert watch.check(f.push, f.log, NOW, free=19, sizes=dict, run=f.run) == "warned"
    assert f.ran == du.PRUNES and len(f.pushed) == 1  # only the low-disk prune and push
    assert any(line.startswith("DISK UPKEEP not run (ModuleNotFoundError") for line in f.logs)


def test_a_push_that_raises_does_not_stop_the_round_and_is_tried_again():
    f = Fake(results=[False])
    calls = []

    def boom(title, msg):
        calls.append(title)
        raise OSError("no network")

    assert du.daily(f.run, boom, f.log, NOW) == "failed"
    assert any("DISK UPKEEP push failed: OSError" in line for line in f.logs)
    assert du.daily(f.run, boom, f.log, NOW + RETRY) == "failed"
    assert len(calls) == 2  # not marked as told, so the next failure tries to tell Dilshan again


@pytest.mark.parametrize("results, pruned", [([False], "0 of 2"), ([True], "2 of 2")])
def test_a_low_disk_round_with_the_upkeep_due_prunes_only_twice(results, pruned):
    f = Fake(results=results)  # [False]: Docker hung, each call ran to its 120 s timeout (lesson 23)
    assert dw.check(f.push, f.log, NOW, free=19, sizes=dict, run=f.run) == "warned"
    assert f.ran == du.PRUNES  # not the upkeep's 2 and then the watch's 2
    assert f.pushed[-1][0] == "ARVEX office: disk getting full" and f"Cache pruned: {pruned} steps" in f.pushed[-1][1]


def test_the_low_disk_prune_still_runs_when_the_upkeep_is_not_due():
    f = Fake()
    assert f.daily(NOW) == "pruned"
    assert dw.check(f.push, f.log, NOW + 60, free=19, sizes=dict, run=f.run) == "warned"
    assert len(f.ran) == 4 and "Cache pruned: 2 of 2 steps" in f.pushed[-1][1]


def test_an_upkeep_that_raises_leaves_the_disk_watch_working(monkeypatch):
    def broken(*a):
        raise KeyError("next")

    monkeypatch.setattr(dw, "upkeep", broken)
    f = Fake()
    assert dw.check(f.push, f.log, NOW, free=19, sizes=dict, run=f.run) == "warned"
    assert f.ran == du.PRUNES and len(f.pushed) == 1
    assert "DISK UPKEEP failed: KeyError" in f.logs


def test_without_a_clock_it_uses_the_time_now(monkeypatch):
    monkeypatch.setattr(du.time, "time", lambda: NOW)
    f = Fake()
    assert du.daily(f.run, f.push, f.log) == "pruned"
    assert json.loads(du.STATE.read_text(encoding="utf-8"))["next"] == NOW + DAY
    assert du.daily(f.run, f.push, f.log) == ""  # not due again the same day


def test_a_next_saved_under_a_wrong_clock_is_due_now():
    du.STATE.write_text(json.dumps({"next": NOW + 30 * DAY}), encoding="utf-8")
    f = Fake()
    assert f.daily(NOW) == "pruned"
