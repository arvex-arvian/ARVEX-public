"""The runner tasks' start wrapper (#1687): no trigger starts a runner the Docker guard paused. No real runner."""

import importlib.util
import json
import pathlib
import sys

import pytest

OFFICE = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"
spec = importlib.util.spec_from_file_location("runner_start", OFFICE / "runner_start.py")
rs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rs)

CMD = [r"C:\gitea\runner2\act_runner.exe", "daemon", "--config", r"C:\gitea\runner2\config.yaml"]


class Starter:
    def __init__(self, code=0):
        self.code, self.started = code, []

    def __call__(self, cmd):
        self.started.append(cmd)
        return self.code


def state(tmp_path, value, name="docker_guard_state.json"):
    path = tmp_path / name
    path.write_text(json.dumps(value), encoding="utf-8")
    return tmp_path / "docker_guard_state.json"


@pytest.mark.parametrize("kind", ["plan", "disk", "guard"])
def test_a_paused_runner_is_not_started_by_a_logon_or_any_other_trigger(tmp_path, kind):
    start, logged = Starter(), []
    path = state(tmp_path, {"paused_by": kind, "since": 1.0, "runners": ["DILSHAN-2", "DILSHAN-3"]})
    assert rs.main(CMD, path, start, logged.append) == 0  # a success: the task doesn't retry every minute
    assert start.started == []
    assert logged == [f"runner start skipped: docker guard paused ({kind}): {CMD[0]}"]


def test_a_pause_left_only_in_the_bak_still_holds(tmp_path):
    start, logged = Starter(), []
    path = state(tmp_path, {"paused_by": "plan"}, name="docker_guard_state.json.bak")
    assert rs.main(CMD, path, start, logged.append) == 0 and start.started == []
    assert logged[-1] == f"runner start skipped: docker guard paused (plan): {CMD[0]}"


@pytest.mark.parametrize("value", [None, {}, {"paused_by": None}, {"paused_by": ""}, {"paused_by": False}])
def test_with_no_pause_the_runner_starts_as_before_and_its_exit_code_is_the_tasks(tmp_path, value):
    start = Starter(code=3)
    path = tmp_path / "docker_guard_state.json" if value is None else state(tmp_path, value)
    assert rs.main(CMD, path, start, lambda m: None) == 3
    assert start.started == [CMD]


def test_no_runner_command_starts_nothing(tmp_path):
    start, logged = Starter(), []
    assert rs.main([], tmp_path / "none.json", start, logged.append) == 2 and start.started == []
    assert logged == ["runner start: no runner command given"]


def test_the_runners_ctrl_c_does_not_end_the_wrapper_before_the_runner(tmp_path, monkeypatch):
    """gentle_runner's Ctrl+C reaches the whole console: the wrapper waits for the runner to finish its jobs."""
    class Proc:
        waits = 0

        def wait(self):
            Proc.waits += 1
            if Proc.waits == 1:
                raise KeyboardInterrupt
            return 0

    monkeypatch.setattr(rs, "LOG", tmp_path / "runner_start.log")
    monkeypatch.setattr(rs.subprocess, "Popen", lambda cmd, **kw: Proc())
    monkeypatch.setattr(rs.runner_windows, "tie_to_me", lambda proc: True)
    assert rs.run(CMD) == 0 and Proc.waits == 2
    assert not (tmp_path / "runner_start.log").exists()  # tied to the wrapper: nothing to warn about


def test_a_runner_that_could_not_be_tied_to_the_wrapper_is_logged(tmp_path, monkeypatch):
    class Proc:
        def wait(self):
            return 0

    monkeypatch.setattr(rs, "LOG", tmp_path / "runner_start.log")
    monkeypatch.setattr(rs.subprocess, "Popen", lambda cmd, **kw: Proc())
    monkeypatch.setattr(rs.runner_windows, "tie_to_me", lambda proc: False)
    assert rs.run(CMD) == 0
    assert "may leave this runner running" in (tmp_path / "runner_start.log").read_text(encoding="utf-8")


def test_the_log_line_survives_a_log_file_it_cannot_write(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(rs, "LOG", tmp_path / "missing" / "runner_start.log")
    rs.log_line("runner start skipped: docker guard paused (plan): x")
    assert "paused (plan)" in capsys.readouterr().out


@pytest.mark.skipif(sys.platform == "win32", reason="the real job object is made on Windows")
def test_tying_is_a_no_op_off_windows():
    assert rs.runner_windows.tie_to_me(object()) is False


def test_running_lists_runners_with_a_process_and_says_none_when_it_cannot_tell():
    class Win:
        runners = {"DILSHAN-2": (), "DILSHAN-3": ()}

        def __init__(self, pids=None, fails=False):
            self.pids, self.fails = pids or {}, fails

        def find_pid(self, name):
            if self.fails:
                raise RuntimeError("could not list processes")
            return self.pids.get(name)

    assert rs.runner_windows.running(Win({"DILSHAN-3": 42})) == ["DILSHAN-3"]
    assert rs.runner_windows.running(Win()) == []
    assert rs.runner_windows.running(Win(fails=True)) is None
