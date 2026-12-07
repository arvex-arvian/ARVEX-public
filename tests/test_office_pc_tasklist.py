"""#2215 (lesson 29): one tasklist helper for the shrink's diskpart check and the restore's wait. Fake runs only."""

import importlib.util
import pathlib
import subprocess
import sys
import types

OFFICE_PC = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"
sys.path.insert(0, str(OFFICE_PC))
sys.modules.setdefault("import_bundles", types.SimpleNamespace(AUTH="", call=None))  # no token file, no Gitea


def load(name):
    spec = importlib.util.spec_from_file_location(name, OFFICE_PC / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


restore, shrink = load("restore_after_shrink"), load("shrink")
CSV = '"diskpart.exe","4242","Console","1","9,000 K"\n'


def run_giving(stdout="", code=0, error=None):
    seen = []

    def run(args, **kw):
        seen.append(args)
        if error:
            raise error
        return subprocess.CompletedProcess(args, code, stdout, "")

    return run, seen


def test_rows_and_failures():
    run, seen = run_giving(CSV)
    assert restore.tasklist_rows("IMAGENAME eq diskpart.exe", run) == [["diskpart.exe", "4242", "Console", "1",
                                                                         "9,000 K"]]
    assert seen[0][:3] == ["tasklist", "/FI", "IMAGENAME eq diskpart.exe"]
    assert restore.tasklist_rows("x", run_giving("INFO: No tasks are running.\n")[0]) == []
    assert restore.tasklist_rows("x", run_giving(code=1)[0]) is None
    assert restore.tasklist_rows("x", run_giving(error=subprocess.TimeoutExpired("tasklist", 30))[0]) is None


def test_both_users_read_the_same_helper(monkeypatch):
    run, _ = run_giving(CSV)
    assert shrink.diskpart_pid(run) == "4242"
    assert shrink.diskpart_pid(run_giving(code=1)[0]) == "unknown"
    assert shrink.diskpart_pid(run_giving("")[0]) is None
    monkeypatch.setattr(restore.subprocess, "run", run)
    assert restore.running("diskpart.exe") and restore.running(pid=4242) and not restore.running(pid=42)
    monkeypatch.setattr(restore.subprocess, "run", run_giving(error=OSError("no tasklist"))[0])
    assert restore.running("diskpart.exe")  # can't tell: still running, never a wrong "ended"


def test_diskpart_pid_goes_through_the_shared_helper(monkeypatch):
    calls = []

    def rows(query, run):
        calls.append(query)
        return [["diskpart.exe", "7"]]

    monkeypatch.setattr(shrink.restore, "tasklist_rows", rows)
    assert shrink.diskpart_pid(run_giving(CSV)[0]) == "7"  # the stub's pid, not the CSV's: no tasklist of its own
    assert calls == ["IMAGENAME eq diskpart.exe"]
