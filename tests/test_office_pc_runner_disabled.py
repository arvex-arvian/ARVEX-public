"""#2211: with no pause saved, a runner task left disabled is an alert on the health page (it won't start at logon).
Fakes only: the real task read refuses to run under pytest."""

import importlib.util
import pathlib
import sys

OFFICE_PC = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"
sys.path.insert(0, str(OFFICE_PC))


def load(name):
    spec = importlib.util.spec_from_file_location(name, OFFICE_PC / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rows, rw = load("guard_rows"), load("runner_windows")
NOW = 1_800_000_000.0


class FakeWindows:
    def __init__(self, off=(), broken=False):
        self.runners, self.off, self.broken = rw.RUNNERS, set(off), broken

    def disabled_tasks(self):
        if self.broken:
            raise RuntimeError("can't read")
        return self.off


def test_a_disabled_task_with_no_pause_is_an_alert_that_says_how_to_fix_it():
    row = rows.docker_row({}, NOW, (), ["DILSHAN-3"])
    assert row["state"] == "alert" and "DILSHAN-3" in row["detail"]
    assert 'schtasks /Change /TN "ARVEX runner 3" /ENABLE' in row["detail"]


def test_all_tasks_enabled_is_ok_and_an_unreadable_check_says_so():
    assert rows.docker_row({}, NOW, (), []) == {"name": "Docker guard", "state": "ok",
                                                "detail": "Docker works and the runners are on."}
    assert "Could not check the runner tasks" in rows.docker_row({}, NOW, (), None)["detail"]


def test_during_a_pause_disabled_tasks_are_expected_and_not_flagged_again():
    row = rows.docker_row({"paused_by": "plan", "since": NOW - 60, "runners": ["DILSHAN-2"]}, NOW, [], ["DILSHAN-2"])
    assert row["state"] == "ok" and "/ENABLE" not in row["detail"]


def test_disabled_lists_the_runners_whose_task_is_off():
    assert rw.disabled(FakeWindows(off={"DILSHAN-2"})) == ["DILSHAN-2"]
    assert rw.disabled(FakeWindows()) == []
    assert rw.disabled(FakeWindows(broken=True)) is None


def fake_run(monkeypatch, out="", code=0, error=None):
    calls = []

    def run(cmd, **kw):
        calls.append((cmd, kw))
        if error:
            raise error
        return rw.subprocess.CompletedProcess(cmd, code, out, "")

    monkeypatch.setattr(rw.subprocess, "run", run)
    return calls


def test_the_real_read_is_one_short_call_for_both_tasks(monkeypatch):
    calls = fake_run(monkeypatch, "ARVEX runner 2=Ready\nARVEX runner 3=Disabled\n")
    assert rw.disabled() == ["DILSHAN-3"]
    assert len(calls) == 1 and calls[0][1]["timeout"] == 10
    assert "'ARVEX runner 2','ARVEX runner 3'" in calls[0][0][-1]


def test_the_real_read_says_can_not_tell_for_a_hang_a_missing_task_or_odd_output(monkeypatch):
    fake_run(monkeypatch, error=rw.subprocess.TimeoutExpired("powershell", 10))
    assert rw.disabled() is None
    fake_run(monkeypatch, error=FileNotFoundError())
    assert rw.disabled() is None
    fake_run(monkeypatch, "", code=1)
    assert rw.disabled() is None
    fake_run(monkeypatch, "ARVEX runner 2=Disabled\n")  # the other task is missing
    assert rw.disabled() is None
