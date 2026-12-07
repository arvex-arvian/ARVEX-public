"""Light and full mode (#1617): a capacity change waits for running jobs and never stops one. Fakes only, no sleeps."""

import importlib.util
import json
import pathlib
import re

import pytest

SCRIPT = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc" / "gentle_runner.py"
spec = importlib.util.spec_from_file_location("gentle_runner", SCRIPT)
gr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gr)

CONFIG = "runner:\n  capacity: 10\n  timeout: 2h\n"


class FakeWin:
    """A runner with `busy_polls` polls of running jobs after Ctrl+C. `stuck` means the jobs never finish."""

    def __init__(self, capacity=10, pid=42, busy_polls=0, stuck=False, ctrl_c_ok=True, start_ok=True):
        self.configs = {n: f"runner:\n  capacity: {capacity}\n  timeout: 2h\n" for n in gr.RUNNERS}
        self.pid, self.polls, self.stuck = pid, busy_polls, stuck
        self.ctrl_c_ok, self.start_ok = ctrl_c_ok, start_ok
        self.calls = []

    def read_config(self, name):
        return self.configs[name]

    def write_config(self, name, text):
        self.calls.append(("write", name))
        self.configs[name] = text

    def find_pid(self, name):
        return self.pid

    def ctrl_c(self, pid):
        self.calls.append(("ctrl_c", pid))
        return self.ctrl_c_ok

    def is_alive(self, pid):
        self.calls.append(("alive", pid))
        if self.stuck:
            return True
        self.polls -= 1
        return self.polls >= 0

    def start_task(self, name):
        self.calls.append(("start", name))
        return self.start_ok


class Clock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += s


def run(mode, cap, win, tmp_path, names=None):
    clock, said = Clock(), []
    code = gr.set_mode(mode, cap, names or list(gr.RUNNERS), win, said.append, tmp_path / "mode.json",
                       clock.sleep, clock.now)
    return code, said, clock


def test_a_running_job_is_waited_for_and_the_runner_restarts_only_after_it_finishes(tmp_path):
    win = FakeWin(busy_polls=5)
    code, said, clock = run("light", 3, win, tmp_path, ["DILSHAN-2"])
    assert code == 0
    assert gr.current_capacity(win.configs["DILSHAN-2"]) == 3
    kinds = [c[0] for c in win.calls]
    assert kinds.index("ctrl_c") < kinds.index("start")
    assert kinds.count("alive") == 6 and kinds[-1] == "start"  # started only once the jobs were gone
    assert clock.t == 5 * gr.POLL  # it waited by polling, not by a force
    assert json.loads((tmp_path / "mode.json").read_text(encoding="utf-8"))["capacity"] == {"DILSHAN-2": 3}


def test_jobs_still_running_at_the_limit_are_reported_and_left_alone(tmp_path):
    win = FakeWin(stuck=True)
    code, said, clock = run("light", 3, win, tmp_path, ["DILSHAN-3"])
    assert code == 1
    assert ("start", "DILSHAN-3") not in win.calls  # the runner was not restarted under its jobs
    assert clock.t >= gr.WAIT
    assert any("NOT stopped" in line for line in said)
    st = json.loads((tmp_path / "mode.json").read_text(encoding="utf-8"))
    assert st["pending"] == ["DILSHAN-3"] and "DILSHAN-3" not in st["capacity"]


def test_running_light_twice_or_full_when_already_full_does_nothing(tmp_path):
    win = FakeWin(capacity=3)
    code, said, _ = run("light", 3, win, tmp_path)
    assert code == 0 and win.calls == [] and all("nothing to do" in s for s in said[:2])
    again, _, _ = run("light", 3, win, tmp_path)
    assert again == 0 and win.calls == []
    full = FakeWin(capacity=10)
    assert run("full", 10, full, tmp_path)[0] == 0 and full.calls == []


def test_a_runner_that_is_not_running_is_just_started_with_the_new_capacity(tmp_path):
    win = FakeWin(pid=None)
    code, _, _ = run("full", 10, win, tmp_path, ["DILSHAN-2"])
    assert code == 0 and [c[0] for c in win.calls] == ["start"]


def test_a_failed_ctrl_c_changes_nothing_and_is_pending(tmp_path):
    win = FakeWin(ctrl_c_ok=False)
    code, said, _ = run("light", 2, win, tmp_path, ["DILSHAN-2"])
    assert code == 1 and ("start", "DILSHAN-2") not in win.calls
    assert json.loads((tmp_path / "mode.json").read_text(encoding="utf-8"))["pending"] == ["DILSHAN-2"]


def test_a_task_that_will_not_start_again_is_reported(tmp_path):
    code, said, _ = run("light", 2, FakeWin(start_ok=False), tmp_path, ["DILSHAN-2"])
    assert code == 1 and any("by hand" in s for s in said)


def test_a_config_without_a_capacity_line_is_left_alone(tmp_path):
    win = FakeWin()
    win.configs["DILSHAN-2"] = "runner:\n  timeout: 2h\n"
    code, said, _ = run("light", 2, win, tmp_path, ["DILSHAN-2"])
    assert code == 1 and win.calls == [] and "no 'capacity:'" in said[0]


def test_a_pending_runner_gets_ctrl_c_again_when_the_same_command_is_repeated(tmp_path):
    stuck = FakeWin(stuck=True)
    assert run("light", 3, stuck, tmp_path, ["DILSHAN-3"])[0] == 1
    assert gr.current_capacity(stuck.configs["DILSHAN-3"]) == 3  # config says 3, the process still runs with 10
    stuck.stuck, stuck.polls, stuck.calls = False, 2, []
    code, _, _ = run("light", 3, stuck, tmp_path, ["DILSHAN-3"])
    kinds = [c[0] for c in stuck.calls]
    assert code == 0 and kinds.index("ctrl_c") < kinds.index("start")
    assert json.loads((tmp_path / "mode.json").read_text(encoding="utf-8"))["pending"] == []


def test_a_failed_ctrl_c_is_retried_by_the_same_command(tmp_path):
    win = FakeWin(ctrl_c_ok=False)
    assert run("light", 2, win, tmp_path, ["DILSHAN-2"])[0] == 1
    win.ctrl_c_ok, win.calls = True, []
    assert run("light", 2, win, tmp_path, ["DILSHAN-2"])[0] == 0
    assert ("ctrl_c", 42) in win.calls and ("start", "DILSHAN-2") in win.calls


def test_a_later_success_clears_that_runners_pending_mark(tmp_path):
    run("light", 3, FakeWin(stuck=True), tmp_path, ["DILSHAN-3"])
    run("light", 3, FakeWin(), tmp_path, ["DILSHAN-3"])
    st = json.loads((tmp_path / "mode.json").read_text(encoding="utf-8"))
    assert st["pending"] == [] and st["capacity"] == {"DILSHAN-3": 3}


class Watched(FakeWin):
    """Records the state file's drain marks each time the script looks at the runner while it drains."""

    def __init__(self, path, **kw):
        super().__init__(**kw)
        self.path, self.seen = path, []

    def is_alive(self, pid):
        self.seen.append(json.loads(self.path.read_text(encoding="utf-8")).get("draining"))
        return super().is_alive(pid)


def run_at(mode, cap, win, tmp_path, names, wall=1_000_000):
    clock = Clock()
    return gr.set_mode(mode, cap, names, win, lambda s: None, tmp_path / "mode.json", clock.sleep, clock.now,
                       lambda: wall + clock.t)


def test_a_draining_runner_is_marked_until_it_restarts_then_the_mark_is_gone(tmp_path):
    win = Watched(tmp_path / "mode.json", busy_polls=2)
    assert run_at("light", 3, win, tmp_path, ["DILSHAN-2"]) == 0
    until = 1_000_000 + gr.WAIT + gr.DRAIN_MARGIN
    assert win.seen and all(seen == {"DILSHAN-2": until} for seen in win.seen)  # marked before and through the wait
    assert json.loads((tmp_path / "mode.json").read_text(encoding="utf-8"))["draining"] == {}


@pytest.mark.parametrize("kw", [{"stuck": True}, {"ctrl_c_ok": False}, {"start_ok": False}])
def test_a_drain_that_ends_pending_or_failed_drops_its_mark_too(tmp_path, kw):
    assert run_at("light", 3, FakeWin(**kw), tmp_path, ["DILSHAN-2"]) == 1  # red as pending or failed instead
    assert json.loads((tmp_path / "mode.json").read_text(encoding="utf-8"))["draining"] == {}


@pytest.mark.parametrize("start_ok", [True, False])
def test_in_a_two_runner_run_the_first_runners_mark_is_gone_while_the_second_drains(tmp_path, start_ok):
    # the default run does DILSHAN-2 then DILSHAN-3: a DILSHAN-2 that never comes back is red during DILSHAN-3's wait
    win = Watched(tmp_path / "mode.json", busy_polls=4, start_ok=start_ok)
    run_at("light", 3, win, tmp_path, ["DILSHAN-2", "DILSHAN-3"])
    second = [seen for seen in win.seen if "DILSHAN-3" in seen]
    assert second and all(set(seen) == {"DILSHAN-3"} for seen in second)
    assert json.loads((tmp_path / "mode.json").read_text(encoding="utf-8"))["draining"] == {}


def test_a_runner_that_needs_no_drain_gets_no_mark_and_another_runs_mark_stays(tmp_path):
    gr.save({"draining": {"DILSHAN-3": 1_000_000 + 600, "OLD": 1_000_000 - 1}}, tmp_path / "mode.json")
    assert run_at("light", 3, FakeWin(pid=None), tmp_path, ["DILSHAN-2"]) == 0
    assert json.loads((tmp_path / "mode.json").read_text(encoding="utf-8"))["draining"] == {"DILSHAN-3": 1_000_600}


def test_capacity_edit_changes_only_the_capacity_line():
    assert gr.with_capacity(CONFIG, 3) == "runner:\n  capacity: 3\n  timeout: 2h\n"
    assert gr.current_capacity(CONFIG) == 10


@pytest.mark.parametrize("argv", [["light"], ["light", "--capacity", "0"], ["full", "--capacity", "99"],
                                  ["light", "--capacity", "3", "--runners", "NOPE"]])
def test_bad_arguments_are_refused_before_anything_runs(argv):
    win = FakeWin()
    assert gr.main(argv, win) == 2 and win.calls == []


def test_no_code_path_stops_or_kills_a_job_container_or_process():
    code = "\n".join(line.split("#")[0] for line in SCRIPT.read_text(encoding="utf-8").splitlines())
    for banned in (r"docker\W+(stop|kill|rm)", r"taskkill", r"\.kill\(", r"\.terminate\(", r"/End", r"Stop-Process",
                   r"SIGKILL", r"os\.kill"):
        assert not re.search(banned, code, re.I), banned
    assert '"docker"' not in code  # it does not talk to Docker at all
