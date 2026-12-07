"""The office runners and the real Windows calls for light and full mode (#1617), moved out of gentle_runner.py (#1778).

gentle_runner.py re-exports every name here.
"""
from __future__ import annotations

import pathlib
import subprocess
import sys

RUNNERS = {  # runner name -> (its scheduled task, its folder, the text its process command line has)
    "DILSHAN-2": ("ARVEX runner 2", pathlib.Path(r"C:\gitea\runner2"), "runner2"),
    "DILSHAN-3": ("ARVEX runner 3", pathlib.Path(r"C:\gitea\runner3"), "runner3"),
}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
KILL_ON_JOB_CLOSE = 0x2000


def tie_to_me(proc: subprocess.Popen) -> bool:
    """#1687: puts the runner runner_start.py started in a kill-on-close job, so `schtasks /End`, which ends only the
    task's own process (the wrapper), still ends the runner as it did before. False when that could not be done."""
    if sys.platform != "win32":
        return False
    import ctypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = ctypes.c_void_p
    k32.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    k32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    job = k32.CreateJobObjectW(None, None)  # never closed: it must live as long as this process
    info = (ctypes.c_byte * 144)()  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION, 64-bit Python
    ctypes.c_uint32.from_buffer(info, 16).value = KILL_ON_JOB_CLOSE  # its BasicLimitInformation.LimitFlags
    return bool(job and k32.SetInformationJobObject(job, 9, info, len(info))  # 9: JobObjectExtendedLimitInformation
                and k32.AssignProcessToJobObject(job, int(proc._handle)))


def running(win=None) -> list[str] | None:
    """Runners with an act_runner process now, for the health page's Docker guard row (#1687); None: can't tell."""
    win = Windows() if win is None else win
    try:
        return [name for name in win.runners if win.find_pid(name) is not None]
    except RuntimeError:
        return None


def disabled(win=None) -> list[str] | None:
    """Runners whose scheduled task is disabled (#2211): with no pause saved, such a task won't start at logon, and
    nothing else would say so. None: can't tell."""
    win = Windows() if win is None else win
    try:
        off = win.disabled_tasks()
        return [name for name in win.runners if name in off]
    except RuntimeError:
        return None


class Windows:
    """The real calls. Tests replace this whole class with a fake, so none of these run there."""

    def __init__(self, runners: dict | None = None) -> None:
        self.runners = RUNNERS if runners is None else runners

    def config_path(self, name: str) -> pathlib.Path:
        return self.runners[name][1] / "config.yaml"

    def find_pid(self, name: str) -> int | None:
        marker = self.runners[name][2]
        script = ("(Get-CimInstance Win32_Process -Filter \"Name like '%act_runner%' or Name like '%gitea-runner%'\" "
                  f"| Where-Object {{ $_.CommandLine -like '*{marker}*' }} | Select-Object -First 1).ProcessId")
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True,
                               timeout=30, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
        except (subprocess.TimeoutExpired, OSError):
            raise RuntimeError("could not list processes") from None
        out = r.stdout.strip()
        return int(out) if out.isdigit() else None

    def disabled_tasks(self) -> set[str]:
        """The runners whose task is disabled, read in one call capped at 10 s (like docker_guard.schtask), so a hung
        Task Scheduler can't stretch a Delivery Lead round. State is not translated, unlike schtasks. A missing task
        or an unreadable answer is a RuntimeError."""
        tasks = {task: name for name, (task, _folder, _marker) in self.runners.items()}
        names = ",".join(f"'{task}'" for task in tasks)
        script = (f"Get-ScheduledTask -TaskName {names} -ErrorAction Stop "
                  "| ForEach-Object { \"$($_.TaskName)=$($_.State)\" }")
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True,
                               timeout=10, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
        except (subprocess.TimeoutExpired, OSError):
            raise RuntimeError("could not read the tasks") from None
        if r.returncode != 0:
            raise RuntimeError("no such task")
        states = dict(line.strip().split("=", 1) for line in r.stdout.splitlines() if "=" in line)
        if set(states) != set(tasks):
            raise RuntimeError("a task is missing")
        return {tasks[task] for task, state in states.items() if state == "Disabled"}

    def is_alive(self, pid: int) -> bool:
        try:
            r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True,
                               timeout=30, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
        except (subprocess.TimeoutExpired, OSError):
            return True  # can't tell: assume it is still there, never assume it is gone
        return str(pid) in r.stdout

    def ctrl_c(self, pid: int) -> bool:
        """Sends Ctrl+C to the runner's console. A helper process does it, so this script's own console is kept.

        #2387: every std handle is given, none inherited: from a background shell with no console, Windows' copy of an
        invalid inherited handle failed with WinError 6 and the runner was never asked to stop."""
        code = ("import ctypes,sys;k=ctypes.windll.kernel32;k.FreeConsole();"
                "ok=k.AttachConsole(int(sys.argv[1]));k.SetConsoleCtrlHandler(None,True);"
                "sys.exit(0 if ok and k.GenerateConsoleCtrlEvent(0,0) else 1)")
        try:
            r = subprocess.run([sys.executable, "-c", code, str(pid)], timeout=30, creationflags=NO_WINDOW,
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (subprocess.TimeoutExpired, OSError):
            return False
        return r.returncode == 0

    def start_task(self, name: str) -> bool:
        try:
            r = subprocess.run(["schtasks", "/Run", "/TN", self.runners[name][0]], capture_output=True, text=True,
                               timeout=30, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
        except (subprocess.TimeoutExpired, OSError):
            return False
        return r.returncode == 0

    def read_config(self, name: str) -> str:
        return self.config_path(name).read_text(encoding="utf-8")

    def write_config(self, name: str, text: str) -> None:
        path = self.config_path(name)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
