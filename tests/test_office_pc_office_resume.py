"""Resume after a planned pause (#2387): flag first, each runner as soon as it is free, never over a new pause.

Fakes and a fake clock only: no real processes, schtasks or sleeps. The "still paused" push and WinError 6 are in
test_office_pc_still_paused.py."""

import importlib.util
import pathlib

import pytest

from tests.test_office_pc_docker_guard import NOW

HERE = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


res = load("office_resume")
rc = load("runner_change")
rw = load("runner_windows")


class Office:
    """Runners by name with the polls each still drains for (0: already stopped). One event list for the order."""

    def __init__(self, draining, clear_ok=True, start_ok=True):
        self.draining, self.clear_ok, self.start_ok = dict(draining), clear_ok, start_ok
        self.events, self.t, self.pause = [], 0.0, ""

    def clear(self):
        self.events.append("clear")
        return self.clear_ok

    def alive(self, name):
        return self.draining[name] > 0

    def start(self, name):
        self.events.append(("start", name))
        return self.start_ok

    def sleep(self, s):
        self.events.append("sleep")
        self.t += s
        self.draining = {n: max(0, left - 1) for n, left in self.draining.items()}

    def run(self, names=None, wait=3600):
        said = []
        code = res.resume_each(names or list(self.draining), self.clear, self.alive, self.start, said.append,
                               self.sleep, lambda: self.t, wait, held=lambda: self.pause)
        return code, said


def test_the_flag_is_cleared_before_the_first_start():
    office = Office({"R1": 0, "R2": 0})
    code, said = office.run()
    assert code == 0 and office.events[0] == "clear" and office.events[1:] == [("start", "R1"), ("start", "R2")]
    assert said[-1] == "Resumed: started R1, R2."


def test_a_flag_that_cannot_be_cleared_starts_nothing():
    office = Office({"R1": 0, "R2": 3}, clear_ok=False)
    code, said = office.run()
    assert code == 1 and office.events == ["clear"] and "no runner was started" in said[0]


def test_replay_4_dec_runner_3_draining_5_jobs_starts_when_its_last_job_ends():
    # 4 Dec: the resume waited for every runner before clearing the flag, and runner 3 was left stopped
    office = Office({"R1": 0, "R2": 0, "R3": 5})
    code, said = office.run()
    assert code == 0
    assert office.events[:3] == ["clear", ("start", "R1"), ("start", "R2")]  # before any wait for runner 3
    assert office.events[3:] == ["sleep"] * 5 + [("start", "R3")]  # the poll its process is gone
    assert office.t == 5 * res.POLL


def test_runners_start_one_at_a_time_as_each_finishes():
    office = Office({"R1": 2, "R2": 0, "R3": 4})
    office.run()
    assert office.events == ["clear", ("start", "R2"), "sleep", "sleep", ("start", "R1"), "sleep", "sleep",
                             ("start", "R3")]


def test_a_runner_still_draining_at_the_limit_is_not_started_and_is_named():
    office = Office({"R1": 0, "R3": 10 ** 6})
    code, said = office.run(wait=60)
    assert code == 1 and ("start", "R3") not in office.events and ("start", "R1") in office.events
    assert any("R3: still finishing its jobs after 1 minutes" in line for line in said)
    assert said[-1] == "Resumed: started R1; not started R3."


def test_a_start_that_fails_is_reported():
    office = Office({"R1": 0}, start_ok=False)
    code, said = office.run()
    assert code == 1 and "R1: its task did not start. Start it by hand." in said


def test_a_docker_pause_while_it_waits_is_never_undone():
    # lesson 30: Docker fails while R3 drains; the guard pauses and /Ends R3, so its process is gone next poll
    office = Office({"R1": 0, "R2": 2, "R3": 2})
    real_sleep = office.sleep

    def sleep(s):
        real_sleep(s)
        office.pause = "guard"

    office.sleep = sleep
    code, said = office.run()
    assert code == 1 and office.events == ["clear", ("start", "R1"), "sleep", "sleep"]  # no start after the pause
    assert "A new pause is on (guard), so R2, R3 were not started." in said[-2]
    assert said[-1] == "Resumed: started R1; not started R2, R3."


def test_a_process_list_that_fails_is_never_taken_as_stopped_and_is_said_once():
    office = Office({"R1": 0})
    answers = iter([RuntimeError("could not list processes")] * 3 + [False])

    def alive(name):
        a = next(answers)
        if isinstance(a, Exception):
            raise a
        return a

    office.alive = alive
    code, said = office.run()
    assert code == 0 and office.events == ["clear", "sleep", "sleep", "sleep", ("start", "R1")]
    assert sum("can't tell" in line for line in said) == 1


class FakeGuard:
    TASKS = {"DILSHAN-2": "ARVEX runner 2", "DILSHAN-3": "ARVEX runner 3"}

    def __init__(self, st):
        self.st, self.saved, self.started = st, [], []

    def load(self, log=None, push=None, read_only=False):
        return dict(self.st)

    def save(self, st, log=None):
        self.saved.append(st)
        self.st = dict(st)
        return True

    def start_runners(self, names, run_task, log):
        self.started.append(list(names))
        return list(names)

    def schtask(self, action, task):
        raise AssertionError("never real")


class FakeWin:
    def __init__(self, pids):
        self.pids = pids

    def find_pid(self, name):
        return self.pids.get(name)


def test_the_command_starts_the_runners_the_pause_recorded():
    guard = FakeGuard({"paused_by": "plan", "since": NOW, "runners": ["DILSHAN-3"]})
    said = []
    assert res.main([], dg=guard, win=FakeWin({}), say=said.append) == 0
    assert guard.saved == [{}] and guard.started == [["DILSHAN-3"]]


def test_the_command_reads_the_guard_state_again_before_each_start():
    guard = FakeGuard({"paused_by": "plan", "since": NOW, "runners": ["DILSHAN-2"]})
    guard.save = lambda st, log=None: guard.saved.append(st) or True  # the guard paused again right after the clear
    said = []
    assert res.main([], dg=guard, win=FakeWin({}), say=said.append) == 1
    assert not guard.started and "A new pause is on (plan)" in said[-2]


@pytest.mark.parametrize("kind", ["guard", "disk"])
def test_the_command_never_undoes_a_docker_or_disk_pause(kind):
    guard = FakeGuard({"paused_by": kind, "runners": ["DILSHAN-2"]})
    said = []
    assert res.main([], dg=guard, win=FakeWin({}), say=said.append) == 1
    assert not guard.saved and not guard.started and "docker_guard.py resume" in said[0]


def test_the_command_refuses_an_unknown_runner():
    guard = FakeGuard({})
    assert res.main(["--runners", "DILSHAN-9"], dg=guard, win=FakeWin({}), say=lambda m: None) == 2
    assert not guard.saved
