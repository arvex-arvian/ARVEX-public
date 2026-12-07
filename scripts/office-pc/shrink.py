"""Shrink Docker's disk on the office PC (#1650), and always bring the office back.

    python shrink.py

1. Starts `restore_after_shrink.py` detached, before it stops anything. If that can't start, nothing is stopped.
2. `docker_guard.py pause`: waits for running jobs (up to 20 minutes), stops the runners, sets a planned pause.
3. Stops Docker Desktop, then `wsl --shutdown`. A Docker that hangs on stop doesn't stop the shrink: WSL's shutdown
   stops its disk anyway. If WSL doesn't shut down, the disk is still in use and diskpart is skipped.
4. Compacts Docker's disk with diskpart, which needs a UAC prompt. A declined or unanswered prompt only means no
   compact; it gives up after 25 minutes. diskpart runs in a hidden window: on 17 Nov a click in its console turned
   on QuickEdit select mode, which froze it with no error. Its own output is appended to `shrink_diskpart.log`.
5. In a `finally`: waits for diskpart to end (at most 25 minutes), then starts Docker, clears the pause, starts the
   runners and pushes once (`restore_after_shrink.restore`).

On 14 Nov a shrink hung at step 3 and its session ended, so step 5 never ran and the office stood still for 4 hours.
Now the `finally` covers a hang or a declined prompt, and the detached restore covers a session that ends: it waits
for this process to end (as long as every step above may take), then for diskpart (at most 25 more minutes), and
restores. Whichever comes first restores; the other sees the claim and does nothing, so Dilshan gets one push. The
detached one logs to `restore_after_shrink.log`.

Before step 1 it stops if a diskpart is already running (#1645): on 18 Nov a frozen one from the night before still
held the disk, so the next attach failed with "invalid parameter". Close it or reboot first.
"""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import docker_guard  # noqa: E402 - sits next to this file
import restore_after_shrink as restore  # noqa: E402 - sits next to this file

LOCAL = os.environ.get("LOCALAPPDATA")
VHDX = pathlib.Path(LOCAL) / "Docker" / "wsl" / "disk" / "docker_data.vhdx" if LOCAL else None
RESTORE_LOG = HERE / "restore_after_shrink.log"
DISKPART_LOG = HERE / "shrink_diskpart.log"  # diskpart's own output, appended
STOP_TIMEOUT = restore.STOP_TIMEOUT  # the detached restore's SHRINK_MAX counts on it
# no CREATE_NO_WINDOW: Windows ignores it next to DETACHED_PROCESS, which already gives no console
DETACHED = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
BREAKAWAY = getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0)  # outlive a session that kills its job's processes
CANCELLED = 1223  # ERROR_CANCELLED: the UAC prompt was declined


class ShrinkError(Exception):
    """A step failed in a way that makes going on unsafe."""


def run(cmd: list[str], timeout: float) -> int | None:
    """The exit code, or None when the command hung past `timeout` or could not run."""
    try:
        return subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=restore.NO_WINDOW).returncode
    except (subprocess.TimeoutExpired, OSError):
        return None


def start_restore(log, spawn=subprocess.Popen) -> bool:
    """Starts the detached restore. True when it runs."""
    cmd = [sys.executable, str(HERE / "restore_after_shrink.py"), "--after", str(os.getpid())]
    try:
        with open(RESTORE_LOG, "a", encoding="utf-8") as out:
            for flags in (DETACHED | BREAKAWAY, DETACHED):  # a job that forbids breakaway refuses the first
                try:
                    spawn(cmd, cwd=HERE, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                          creationflags=flags, close_fds=True)
                    return True
                except OSError as e:
                    log(f"SHRINK could not start the restore (flags {flags:#x}): {type(e).__name__}")
    except OSError as e:
        log(f"SHRINK could not open {RESTORE_LOG.name}: {type(e).__name__}")
    return False


def stop_docker(log, run_cmd=run) -> None:
    if run_cmd(["docker", "desktop", "stop"], STOP_TIMEOUT) != 0:
        log("SHRINK Docker Desktop did not stop (hung or failed); shutting WSL down anyway")
    if run_cmd(["wsl", "--shutdown"], STOP_TIMEOUT) != 0:
        raise ShrinkError("WSL did not shut down, so Docker's disk may still be in use; it was not compacted")


def diskpart_pid(run_tasklist=subprocess.run) -> str | None:
    """The pid of a running diskpart, "unknown" when tasklist fails (so not safe to go on), or None when none runs."""
    rows = restore.tasklist_rows("IMAGENAME eq diskpart.exe", run_tasklist)  # the shared tasklist call (#2215)
    if rows is None:
        return "unknown"
    rows = [row for row in rows if row[0].lower() == "diskpart.exe"]
    return rows[0][1] if rows else None


def diskpart_command(script: pathlib.Path, out: pathlib.Path | None = None) -> list[str]:
    """PowerShell that runs diskpart elevated in a hidden window (nothing to click into QuickEdit mode), appends its
    output to `out` and exits with its code, or CANCELLED when UAC is declined."""
    redirect = f' >> "{out}" 2>&1' if out else ""
    args = f'/s /c "diskpart /s "{script}"{redirect}"'.replace("'", "''")  # /s: cmd drops only the outer quotes
    return ["powershell", "-NoProfile", "-NonInteractive", "-Command",
            f"try {{ $p = Start-Process -FilePath cmd.exe -ArgumentList '{args}' -Verb RunAs -WindowStyle Hidden "
            f"-Wait -PassThru -ErrorAction Stop; exit $p.ExitCode }} catch {{ exit {CANCELLED} }}"]


def start_diskpart_log(vhdx: pathlib.Path, log) -> pathlib.Path | None:
    """Appends a timestamp line to DISKPART_LOG. The file, or None when it can't be written (diskpart runs anyway)."""
    try:
        with open(DISKPART_LOG, "a", encoding="utf-8") as f:
            f.write(f"== {time.strftime('%Y-%m-%d %H:%M:%S')} compact {vhdx}\n")
        return DISKPART_LOG
    except OSError as e:
        log(f"SHRINK could not write {DISKPART_LOG.name} ({type(e).__name__}); diskpart's output is not kept")
        return None


def compact(log, run_cmd=run, vhdx: pathlib.Path | None = None) -> bool:
    vhdx = vhdx or VHDX
    out = start_diskpart_log(vhdx, log)
    # a random name, not a fixed one another process could rewrite before the elevated diskpart reads it
    fd, name = tempfile.mkstemp(prefix="arvex-shrink-", suffix=".txt", dir=tempfile.gettempdir())
    script = pathlib.Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(f'select vdisk file="{vhdx}"\nattach vdisk readonly\ncompact vdisk\ndetach vdisk\nexit\n')
        log("SHRINK diskpart started, waiting for UAC Yes")  # a hang after this line is not a missing Yes
        rc = run_cmd(diskpart_command(script, out), restore.WAIT_MAX)
    finally:
        script.unlink(missing_ok=True)
    if rc == 0:
        return True
    if rc is None:
        why = "hung past 25 minutes"
    elif rc == CANCELLED:
        why = "was declined at the UAC prompt"
    else:  # 0x80070057 on 18 Nov: its own output in the log says why
        why = f"failed (exit {rc}, {rc & 0xFFFFFFFF:#010x}), see {out.name if out else 'no log'}"
    log(f"SHRINK diskpart {why}; the disk was not compacted")
    return False


def shrink(log=print, pause=docker_guard.pause, run_cmd=run, spawn=subprocess.Popen, wait=None,
           restore_now=None, find_diskpart=None) -> bool:
    """One shrink. True when the disk was compacted. The office is restored whatever happens after step 1."""
    wait = wait or (lambda: restore.wait_for_shrink(None, log))
    restore_now = restore_now or (lambda: restore.restore(restore.notify, log))
    if VHDX is None:
        log("SHRINK LOCALAPPDATA is not set, so Docker's disk can't be found; nothing was stopped")
        return False
    pid = (find_diskpart or diskpart_pid)()  # a frozen one may still hold the disk, so attach would fail
    if pid == "unknown":
        log("SHRINK could not check for an earlier diskpart (tasklist failed); nothing was stopped")
        return False
    if pid:
        log(f"SHRINK an earlier diskpart is still running (pid {pid}); close it or reboot first")
        return False
    try:
        restore.CLAIM.unlink(missing_ok=True)  # a new shrink: the last one's claim must not stop this restore
    except OSError as e:
        log(f"SHRINK could not clear the last restore claim ({type(e).__name__}), so nothing was stopped")
        return False
    if not start_restore(log, spawn):
        log("SHRINK nothing was stopped: without the detached restore a hang could leave the office down")
        return False
    try:
        pause()
        stop_docker(log, run_cmd)
        return compact(log, run_cmd)
    finally:
        wait()  # an elevated diskpart may outlive a timeout: Docker must not start on a disk being compacted
        restore_now()


if __name__ == "__main__":
    try:
        done = shrink()
    except ShrinkError as err:
        print(f"SHRINK stopped: {err}")
        sys.exit(1)
    print("SHRINK done: Docker's disk compacted." if done else "SHRINK finished without a compact; see above.")
    sys.exit(0 if done else 1)
