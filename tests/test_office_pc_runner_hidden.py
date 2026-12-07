"""#1867: the runners start with no window on Dilshan's screen, and gentle_runner's Ctrl+C still reaches them."""

import importlib.util
import pathlib
import subprocess
import sys
import threading

import pytest

ROOT = pathlib.Path(__file__).parents[1]
OFFICE = ROOT / "scripts" / "office-pc"
sys.path.insert(0, str(OFFICE))
spec = importlib.util.spec_from_file_location("runner_start", OFFICE / "runner_start.py")
rs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rs)
JOIN = (ROOT / "scripts" / "gitea" / "join-runner.ps1").read_text(encoding="utf-8")


def test_the_runner_is_started_with_no_window(monkeypatch):
    seen = {}

    class Proc:
        def wait(self):
            return 0

    def popen(cmd, **kw):
        seen.update(kw, cmd=cmd)
        return Proc()

    monkeypatch.setattr(rs.subprocess, "Popen", popen)
    monkeypatch.setattr(rs.runner_windows, "tie_to_me", lambda proc: True)
    assert rs.run(["act_runner.exe", "daemon"]) == 0
    assert seen["creationflags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0)


def test_join_runner_uses_pythonw_and_swaps_a_wrapped_task():
    assert "function Get-WindowlessPython" in JOIN
    assert "$py = Get-WindowlessPython $py" in JOIN  # new tasks
    assert "$quiet = Get-WindowlessPython $py" in JOIN  # -WrapOnly on a task already wrapped with python.exe
    assert "Set-ScheduledTask -TaskName $TaskName -Action $act" in JOIN
    assert "wscript" not in JOIN.lower()  # a script host in front would let schtasks /End miss the runner (#1687)


def test_a_wrapped_task_with_no_pythonw_is_not_called_windowless():
    wrap_only = JOIN.split("if ($WrapOnly) {", 1)[1]
    assert 'if ($py -like "*\\pythonw.exe") {' in wrap_only  # only a real pythonw.exe is "already done"
    assert "was left unchanged and still opens a window" in wrap_only and "exit 1" in wrap_only


def test_a_crash_under_pythonw_lands_in_the_log(monkeypatch):
    def broken(state, log):
        raise ValueError("state file unreadable")

    monkeypatch.setattr(rs.runner_pause, "runners_may_run", broken)
    lines = []
    assert rs.cli(["act_runner.exe", "daemon"], log=lines.append) == 1
    assert lines[0].startswith("runner start crashed:\nTraceback") and "state file unreadable" in lines[0]


# It clears the "ignore Ctrl+C" flag a test runner's own console may pass down; a task-started runner has none.
CHILD = ("import ctypes,sys,time\nctypes.windll.kernel32.SetConsoleCtrlHandler(None, False)\n"
         "try:\n    print('ready', flush=True)\n    time.sleep(60)\nexcept KeyboardInterrupt:\n    sys.exit(7)\n")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows consoles only")
def test_ctrl_c_reaches_a_runner_whose_console_has_no_window():
    import runner_windows

    child = subprocess.Popen([sys.executable, "-c", CHILD], creationflags=rs.NO_WINDOW, stdout=subprocess.PIPE,
                             text=True)
    try:
        ready = threading.Thread(target=child.stdout.readline, daemon=True)
        ready.start()
        ready.join(timeout=30)  # inside its try: before the Ctrl+C, however slow the PC is to start Python
        assert not ready.is_alive(), "the child never said ready"
        assert runner_windows.Windows().ctrl_c(child.pid)
        assert child.wait(timeout=20) == 7
    finally:
        if child.poll() is None:
            child.kill()
