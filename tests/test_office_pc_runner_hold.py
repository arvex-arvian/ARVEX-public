"""A Docker guard pause disables the runner tasks; every start enables them first (#1687). No real schtasks."""

import pytest

import tests.test_office_pc_docker_guard as base
from tests.test_office_pc_docker_guard import NOW, R2, R3, STARTED, STOPPED, Fake, dg, pause_now

db_path = base.db_path  # its fixture: a fake Gitea DB and the guard's state file in tmp_path
no_real_runner_list = base.no_real_runner_list  # #2387: autouse, so no test lists the real runner processes


class FailsOn(Fake):
    """schtasks fails for these (action, task) pairs only."""

    def __init__(self, *fails):
        super().__init__()
        self.fails = set(fails)

    def task(self, action, name):
        self.tasks.append((action, name))
        return (action, name) not in self.fails


def test_a_pause_whose_tasks_cannot_be_disabled_still_holds_and_says_so(db_path, monkeypatch, capsys):
    """runner_start.py still holds it, so the exit code and the saved pause don't change."""
    monkeypatch.setattr(dg, "WAIT_IDLE", 0)
    fake = FailsOn(("/DISABLE", R2), ("/DISABLE", R3))
    dg.pause(db_path, run_task=fake.task)  # no SystemExit: exit code 0 as before
    out = capsys.readouterr().out
    assert fake.tasks == STOPPED and dg.load()["paused_by"] == "plan"
    assert f"could not disable {R2}" in out and f"could not disable {R3}" in out
    assert "Paused: stopped DILSHAN-2, DILSHAN-3." in out


def test_the_guards_own_pause_logs_a_task_it_could_not_disable_and_still_pauses(db_path):
    fake = FailsOn(("/DISABLE", R3))
    assert pause_now(fake, db_path) == "paused" and dg.load()["paused_by"] == "guard"
    assert f"could not disable {R3}" in fake.logs and len(fake.pushed) == 1


def test_a_runner_that_was_not_running_is_disabled_too(db_path, monkeypatch, capsys):
    """/End fails for a task that is not running; its logon trigger must still be blocked."""
    monkeypatch.setattr(dg, "WAIT_IDLE", 0)
    fake = FailsOn(("/End", R3))
    dg.pause(db_path, run_task=fake.task)
    assert fake.tasks == STOPPED
    assert dg.load()["runners"] == ["DILSHAN-2"] and "could not stop DILSHAN-3" in capsys.readouterr().out


def test_a_task_that_cannot_be_enabled_is_still_tried_and_reported_as_not_started(db_path, capsys):
    dg.save({"paused_by": "plan", "since": NOW, "runners": ["DILSHAN-2", "DILSHAN-3"]})
    fake = FailsOn(("/ENABLE", R3), ("/Run", R3))  # a disabled task refuses /Run
    dg.resume(fake.call, db_path, look=lambda: "ok", run_task=fake.task)
    out = capsys.readouterr().out
    assert fake.tasks == STARTED and f"could not enable {R3}" in out and "could not start DILSHAN-3" in out


def test_schtask_disables_and_enables_through_change(monkeypatch):
    seen = []
    monkeypatch.setattr(dg.subprocess, "run", lambda cmd, **k: seen.append(cmd) or
                        dg.subprocess.CompletedProcess(cmd, 0, "", ""))
    assert dg.schtask("/DISABLE", R2) and dg.schtask("/ENABLE", R2) and dg.schtask("/End", R2)
    assert seen == [["schtasks", "/Change", "/TN", R2, "/DISABLE"], ["schtasks", "/Change", "/TN", R2, "/ENABLE"],
                    ["schtasks", "/End", "/TN", R2]]


class SeesState(Fake):
    """Records what the pause state says each time a task is enabled or run."""

    def __init__(self):
        super().__init__()
        self.at_start = []

    def task(self, action, name):
        if action in ("/ENABLE", "/Run"):
            self.at_start.append(dg.load())
        return super().task(action, name)


def test_resume_clears_the_pause_before_it_starts_a_runner(db_path):
    """A wrapper that starts at /Run reads the state; a pause still saved would make it skip."""
    dg.save({"paused_by": "plan", "since": NOW, "runners": ["DILSHAN-2", "DILSHAN-3"]})
    fake = SeesState()
    dg.resume(fake.call, db_path, look=lambda: "ok", run_task=fake.task)
    assert fake.tasks == STARTED and fake.at_start == [{}] * 4


def test_the_guards_own_resume_clears_the_pause_before_it_starts_a_runner(db_path):
    dg.save({"paused_by": "guard", "since": NOW, "runners": ["DILSHAN-2", "DILSHAN-3"]})
    fake = SeesState()
    dg.check(fake.call, lambda t, m: fake.pushed.append(m), fake.logs.append, now=NOW + 60, look=lambda: "ok",
             db_path=db_path, run_task=fake.task)
    assert fake.tasks == STARTED and fake.at_start == [{}] * 4


def test_the_two_hour_end_clears_the_pause_before_it_starts_a_runner(db_path):
    dg.save({"paused_by": "plan", "since": NOW, "runners": ["DILSHAN-2", "DILSHAN-3"], "reminded": True})
    fake = SeesState()
    dg.check(fake.call, lambda t, m: fake.pushed.append(m), fake.logs.append, now=NOW + dg.EXPIRE, look=lambda: "ok",
             db_path=db_path, run_task=fake.task, free_disk=lambda: 100.0)
    assert fake.tasks == STARTED and fake.at_start == [{}] * 4


def test_a_resume_that_cannot_clear_the_pause_starts_nothing(db_path, monkeypatch, capsys):
    dg.save({"paused_by": "plan", "since": NOW, "runners": ["DILSHAN-2", "DILSHAN-3"]})
    monkeypatch.setattr(dg.state_file, "save", lambda *a, **k: False)
    fake = Fake()
    with pytest.raises(SystemExit):
        dg.resume(fake.call, db_path, look=lambda: "ok", run_task=fake.task)
    assert not fake.tasks and "Could not clear the pause" in capsys.readouterr().out


def test_a_resume_after_a_partial_stop_enables_every_task_and_runs_only_the_stopped_one(db_path):
    """Runner 3 was idle at pause time: /End failed, but its task was disabled all the same."""
    dg.save({"paused_by": "plan", "since": NOW, "runners": ["DILSHAN-2"]})
    fake = FailsOn()
    dg.resume(fake.call, db_path, look=lambda: "ok", run_task=fake.task)
    assert fake.tasks == [("/ENABLE", R2), ("/ENABLE", R3), ("/Run", R2)]


def test_the_guards_own_resume_after_a_partial_stop_enables_every_task(db_path):
    dg.save({"paused_by": "guard", "since": NOW, "runners": ["DILSHAN-2"]})
    fake = FailsOn()
    assert base.run(fake, db_path, "ok", now=NOW + 60) == "resumed"
    assert fake.tasks == [("/ENABLE", R2), ("/ENABLE", R3), ("/Run", R2)]


def test_a_failed_stop_of_every_runner_leaves_no_task_disabled(db_path):
    fake = FailsOn(("/End", R2), ("/End", R3))
    assert pause_now(fake, db_path) == "stop failed"
    assert fake.tasks[-4:] == [("/DISABLE", R2), ("/DISABLE", R3), ("/ENABLE", R2), ("/ENABLE", R3)]


def test_a_planned_pause_that_stops_nothing_leaves_no_task_disabled(db_path, monkeypatch):
    monkeypatch.setattr(dg, "WAIT_IDLE", 0)
    fake = FailsOn(("/End", R2), ("/End", R3))
    with pytest.raises(SystemExit):
        dg.pause(db_path, run_task=fake.task)
    assert fake.tasks[-2:] == [("/ENABLE", R2), ("/ENABLE", R3)]
