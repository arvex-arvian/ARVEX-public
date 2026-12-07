"""Start wrapper for the runner tasks (#1687): no trigger starts a runner the Docker guard has paused.

On 17 Nov at 11:47am both DILSHAN runners were stopped for work mode (`paused_by: plan`). At 12:02pm the tasks'
"At logon" trigger started them again, and they ran 5 jobs while Dilshan needed the PC. Stopping is not a pause.
So "ARVEX runner 2" and "3" run this with the runner's own command after it (join-runner.ps1 -WrapOnly sets it up):
    python C:\\gitea\\office-tools\\runner_start.py C:\\gitea\\runner2\\act_runner.exe daemon --config ...
While `runner_pause.runners_may_run()` says no, it logs one line and exits 0, whatever started the task. Otherwise it
runs the command and waits for it. The pause also disables the tasks (docker_guard); this holds if that failed.
#1867: no window pops up on Dilshan's screen. The task runs this with pythonw.exe (no console), and the runner gets a
console of its own with no window (CREATE_NO_WINDOW), so gentle_runner's Ctrl+C (AttachConsole) still reaches it.
"""
from __future__ import annotations

import pathlib
import subprocess
import sys
import time
import traceback

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import runner_pause  # noqa: E402 - sits next to this file
import runner_windows  # noqa: E402 - sits next to this file

LOG = HERE / "runner_start.log"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # 0 off Windows


def log_line(msg: str) -> None:
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
    print(line, flush=True)
    try:
        with LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass  # a full disk must not stop the runner from starting


def run(cmd: list[str]) -> int:
    proc = subprocess.Popen(cmd, creationflags=NO_WINDOW)  # a hidden console: no window on his screen
    if not runner_windows.tie_to_me(proc):
        log_line("WARNING runner start: schtasks /End may leave this runner running (no kill-on-close job)")
    while True:
        try:
            return proc.wait()
        except KeyboardInterrupt:  # a Ctrl+C meant for the runner (an older task shares its console); the runner's
            continue


def main(argv: list[str], state: pathlib.Path = runner_pause.DOCKER_STATE, start=run, log=log_line) -> int:
    if not argv:
        log("runner start: no runner command given")
        return 2
    may_run, why = runner_pause.runners_may_run(state, log)
    if not may_run:
        log(f"runner start skipped: {why}: {argv[0]}")
        return 0  # a success, so the task's restart-on-failure doesn't try again every minute
    log(f"runner start: {argv[0]}")
    return start(argv)


def cli(argv: list[str], log=log_line) -> int:
    """pythonw.exe has no console (#1867), so a crash goes to runner_start.log or nowhere."""
    try:
        return main(argv, log=log)
    except Exception:
        log("runner start crashed:\n" + traceback.format_exc().rstrip())
        return 1


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
