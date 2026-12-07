"""Jobs started with a folder and a timeout (#71); the Windows process-tree stop."""

from types import SimpleNamespace

from arvex.jobs import FINISHED, TIMED_OUT, JobManager, _signal_tree, spoken_summary

from .bare_env import bare_env
from .test_jobs import py, settle


async def test_command_runs_in_the_given_folder(tmp_path):
    manager = JobManager()
    job_id = manager.start_command("where", py("import os; print(os.path.basename(os.getcwd()))"), cwd=str(tmp_path))
    job = await settle(manager, job_id)
    assert job.status == FINISHED
    assert job.output_tail == [tmp_path.name]


async def test_command_that_runs_too_long_times_out_and_is_stopped():
    manager = JobManager()
    job_id = manager.start_command("slow", py("import time; time.sleep(60)"), timeout=0.5)
    job = await settle(manager, job_id)
    assert job.status == TIMED_OUT
    assert "timed out" in spoken_summary([job])


async def test_command_inside_its_timeout_finishes_normally():
    manager = JobManager()
    job_id = manager.start_command("quick", py("print(1)"), timeout=30)
    assert (await settle(manager, job_id)).status == FINISHED


async def test_command_gets_only_the_environment_it_is_given(monkeypatch, tmp_path):
    monkeypatch.setenv("ARVEX_TEST_SECRET_VALUE", "hidden")
    manager = JobManager()
    code = "import os; print(os.environ.get('ARVEX_TEST_SECRET_VALUE'), os.environ.get('KEEP'))"
    job_id = manager.start_command("env", py(code), env=bare_env(KEEP="yes"), cwd=str(tmp_path))
    assert (await settle(manager, job_id)).output_tail == ["None yes"]


async def test_stop_something_else_is_not_taken_for_a_job_while_one_runs():
    manager = JobManager()
    manager.start_command("tests command", py("import time; time.sleep(60)"))
    try:
        assert manager.is_cancel_request("the tests command")
        for other in ("the music", "listening", "talking"):
            assert not manager.is_cancel_request(other)
    finally:
        await manager.cancel_all()


def test_windows_stop_signals_the_whole_process_tree():
    class Err(Exception):
        pass

    calls = []

    class Proc:
        def __init__(self, pid, kids=()):
            self.pid, self.kids = pid, list(kids)

        def children(self, recursive):
            assert recursive
            return self.kids

        def terminate(self):
            calls.append(("terminate", self.pid))

        def kill(self):
            calls.append(("kill", self.pid))

    tree = Proc(1, [Proc(2), Proc(3)])
    fake = SimpleNamespace(Error=Err, Process=lambda pid: tree)
    _signal_tree(1, False, fake)
    _signal_tree(1, True, fake)
    assert calls == [("terminate", 2), ("terminate", 3), ("terminate", 1), ("kill", 2), ("kill", 3), ("kill", 1)]

    def gone(pid):
        raise Err()

    _signal_tree(1, True, SimpleNamespace(Error=Err, Process=gone))  # already exited: nothing to do
