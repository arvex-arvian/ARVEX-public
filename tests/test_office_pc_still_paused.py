"""The "office still paused" push asks the real runner state first, and the gentle stop's WinError 6 (#2387).

Fakes only: no real processes, schtasks or PowerShell."""

import subprocess
import sys

import pytest

from tests.test_office_pc_docker_guard import NOW, Fake, dg, plan_round
from tests.test_office_pc_docker_guard import db_path as db_path  # noqa: F401 - its fixture
from tests.test_office_pc_docker_guard import no_real_runner_list as no_real_runner_list  # noqa: F401 - autouse
from tests.test_office_pc_office_resume import rc, res, rw

BOTH = ["DILSHAN-2", "DILSHAN-3"]


def test_not_resumed_needs_a_process_no_drain_and_an_enabled_task():
    assert res.not_resumed(BOTH, BOTH, {}, []) == []
    assert res.not_resumed(BOTH, ["DILSHAN-2"], {}, []) == ["DILSHAN-3"]
    assert res.not_resumed(BOTH, BOTH, {"DILSHAN-3": NOW + 60}, []) == ["DILSHAN-3"]  # up, but stopping on purpose
    assert res.not_resumed(BOTH, ["DILSHAN-2"], {"DILSHAN-3": NOW + 60}, []) == ["DILSHAN-3"]  # drained, mark live
    assert res.not_resumed(BOTH, BOTH, {}, ["DILSHAN-2"]) == ["DILSHAN-2"]  # the pause still holds its task
    assert res.not_resumed(BOTH, None, {}, []) == BOTH  # can't read the processes: the push still comes
    assert res.not_resumed(BOTH, BOTH, {}, None) == BOTH  # can't read the tasks: the same


def test_no_still_paused_push_while_every_runner_runs_and_the_stale_flag_is_cleared(db_path, no_real_runner_list):
    dg.save({"paused_by": "plan", "since": NOW, "runners": BOTH})
    no_real_runner_list["up"] = BOTH
    fake = Fake()
    assert plan_round(fake, db_path, "ok", NOW + dg.REMIND) == "stale"
    assert not fake.pushed and dg.load() == {}
    assert fake.tasks == [("/ENABLE", "ARVEX runner 2"), ("/ENABLE", "ARVEX runner 3")]  # no /Run: they run
    assert any("flag cleared" in line for line in fake.logs)
    assert plan_round(fake, db_path, "ok", NOW + dg.EXPIRE) == "" and not fake.pushed  # no pause left to end


def test_a_stale_flag_that_cannot_be_cleared_is_still_not_pushed(db_path, no_real_runner_list, monkeypatch):
    dg.save({"paused_by": "plan", "since": NOW, "runners": ["DILSHAN-2"]})
    no_real_runner_list["up"] = ["DILSHAN-2"]
    monkeypatch.setattr(dg.state_file, "save", lambda *a, **k: False)
    fake = Fake()
    for minutes in (60, 120):
        assert plan_round(fake, db_path, "ok", NOW + minutes * 60) == "stale"
    assert not fake.pushed and not fake.tasks and dg.load()["paused_by"] == "plan"


@pytest.mark.parametrize("up", [["DILSHAN-2"], BOTH], ids=["drained, mark live", "up and draining"])
def test_a_draining_runner_keeps_the_pause_and_the_push(db_path, no_real_runner_list, up):
    dg.save({"paused_by": "plan", "since": NOW, "runners": BOTH})
    no_real_runner_list["up"] = up
    no_real_runner_list["drains"] = {"DILSHAN-3": NOW + 600}
    fake = Fake()
    assert plan_round(fake, db_path, "ok", NOW + dg.REMIND) == "waiting"
    assert len(fake.pushed) == 1 and not fake.tasks and dg.load()["paused_by"] == "plan"


def test_runners_up_but_their_tasks_still_disabled_keep_the_pause(db_path, no_real_runner_list):
    # still finishing their jobs for the pause after 60 minutes: re-enabling now would let a trigger undo it
    dg.save({"paused_by": "plan", "since": NOW, "runners": BOTH})
    no_real_runner_list["up"] = BOTH
    no_real_runner_list["off"] = BOTH
    fake = Fake()
    assert plan_round(fake, db_path, "ok", NOW + dg.REMIND) == "waiting"
    assert len(fake.pushed) == 1 and not fake.tasks and dg.load()["paused_by"] == "plan"


def test_one_runner_really_stopped_still_gets_the_push(db_path, no_real_runner_list):
    dg.save({"paused_by": "plan", "since": NOW, "runners": BOTH})
    no_real_runner_list["up"] = ["DILSHAN-2"]
    fake = Fake()
    assert plan_round(fake, db_path, "ok", NOW + dg.REMIND) == "waiting"
    assert len(fake.pushed) == 1 and dg.load()["paused_by"] == "plan"


@pytest.mark.parametrize("unread", ["up", "off"])
def test_an_unreadable_process_or_task_list_still_gets_the_push(db_path, no_real_runner_list, unread):
    dg.save({"paused_by": "plan", "since": NOW, "runners": ["DILSHAN-2"]})
    no_real_runner_list["up"] = ["DILSHAN-2"]
    no_real_runner_list[unread] = None
    fake = Fake()
    assert plan_round(fake, db_path, "dead", NOW + dg.REMIND) == "waiting" and len(fake.pushed) == 1


def test_the_runners_are_not_looked_up_between_the_push_and_the_end(db_path, no_real_runner_list, monkeypatch):
    dg.save({"paused_by": "plan", "since": NOW, "reminded": True, "runners": ["DILSHAN-2"]})
    monkeypatch.setattr(dg, "runners_up", lambda: pytest.fail("a PowerShell call each round"))
    assert plan_round(Fake(), db_path, "ok", NOW + dg.REMIND + 60) == "waiting"


def test_runner_helpers_not_copied_yet_mean_cant_tell_not_running(monkeypatch):
    monkeypatch.setitem(sys.modules, "runner_windows", None)  # None: the import raises ImportError
    monkeypatch.setitem(sys.modules, "gentle_runner", None)
    assert res.runners_up() is None and res.tasks_off() is None and res.drain_marks(NOW) == {}


# --- a gentle stop from a background shell (WinError 6) ---

class RaisingWin:
    def read_config(self, name):
        return "runner:\n  capacity: 10\n"

    def write_config(self, name, text):
        pass

    def find_pid(self, name):
        return 42

    def ctrl_c(self, pid):
        raise OSError(6, "The handle is invalid", None, 6)


def test_an_invalid_handle_in_the_ctrl_c_helper_is_reported_not_a_crash():
    said = []
    result = rc.change_runner("DILSHAN-3", 3, RaisingWin(), said.append, sleep=lambda s: None, clock=lambda: 0)
    assert result == "pending" and "DILSHAN-3: could not ask it to stop" in said[0]


def test_the_ctrl_c_helper_never_inherits_this_process_std_handles(monkeypatch):
    # a background shell has no valid std handles; Windows fails to copy an inherited invalid one with WinError 6
    seen = {}

    def run(cmd, **kw):
        seen.update(kw)
        if any(kw.get(h) is None for h in ("stdin", "stdout", "stderr")):
            raise OSError(6, "The handle is invalid", None, 6)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(rw.subprocess, "run", run)
    assert rw.Windows().ctrl_c(42) is True
    assert seen["stdin"] == seen["stdout"] == seen["stderr"] == subprocess.DEVNULL


@pytest.mark.parametrize("call", [lambda w: w.find_pid("DILSHAN-3"), lambda w: w.is_alive(42),
                                  lambda w: w.start_task("DILSHAN-3")])
def test_the_runner_lookups_give_their_own_stdin(monkeypatch, call):
    seen = {}

    def run(cmd, **kw):
        seen.update(kw)
        if kw.get("stdin") is None:
            raise OSError(6, "The handle is invalid", None, 6)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(rw.subprocess, "run", run)
    call(rw.Windows())
    assert seen["stdin"] == subprocess.DEVNULL


def test_the_guard_schtask_gives_its_own_stdin(monkeypatch):
    seen = {}

    def run(cmd, **kw):
        seen.update(kw)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(dg.subprocess, "run", run)
    assert dg.schtask("/Run", "ARVEX runner 3") is True and seen["stdin"] == subprocess.DEVNULL
