"""Restore after a shrink (#1650): whatever happens to the shrink, Docker, the runners and the office come back.

On 14 Nov at 6:56am a shrink stopped the runners and set a planned pause, then Docker hung, the UAC prompt for
diskpart was never answered and the Claude session that ran it ended. Nothing started anything again until about
10am, and no PR merged for over 4 hours.

`shrink.py` starts this script detached *before* it stops anything, so it outlives the shrink and the session:
    python restore_after_shrink.py --after <pid of shrink.py>
It waits until that process has ended (at most SHRINK_MAX, long enough for every step of a slow shrink), then until
no diskpart is running (at most 25 more minutes), so it never starts Docker on a disk being compacted. Then it always:
starts Docker Desktop (through explorer.exe, so not elevated) and waits up to 5 minutes for it to answer, clears the
planned pause, starts both runners and sends one push saying what it did. If Docker never answers, the runners
start anyway and the Docker guard's unplanned path pauses them again until it does.

`shrink.py` runs the same steps itself in its `finally`. Whichever comes first claims the restore through
CLAIM (a file made with O_EXCL), so the office gets exactly one restore and one push per shrink.
"""
from __future__ import annotations

import csv
import os
import pathlib
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import docker_guard  # noqa: E402 - sits next to this file

CLAIM = HERE / "shrink_restore.claim"  # made by the one that restores; shrink.py removes it when it starts
WAIT_MAX = 25 * 60  # a hung diskpart or an unanswered UAC prompt must not keep the office down longer
STOP_TIMEOUT = 120  # shrink.py's limit for `docker desktop stop` and for `wsl --shutdown`
# how long a live shrink may take: pause() waits for jobs, two stop commands, diskpart, then its finally's own wait
# for diskpart, plus a margin. Until then the shrink restores the office itself.
SHRINK_MAX = docker_guard.WAIT_IDLE + 2 * STOP_TIMEOUT + 2 * WAIT_MAX + 5 * 60
DOCKER_WAIT = 5 * 60
POLL = 15
NO_WINDOW = docker_guard.NO_WINDOW


def tasklist_rows(what: str, run=None) -> list[list[str]] | None:
    """`tasklist /FI <what>` as CSV rows (image, pid, ...), or None when tasklist failed or hung. The one tasklist
    call, shared with shrink.py's diskpart_pid (#2215, lesson 29): a fix to one is a fix to both."""
    try:
        r = (run or subprocess.run)(["tasklist", "/FI", what, "/NH", "/FO", "CSV"], capture_output=True, text=True,
                                    timeout=30, creationflags=NO_WINDOW)
    except (subprocess.TimeoutExpired, OSError):
        return None
    if r.returncode != 0:
        return None
    return [row for row in csv.reader(r.stdout.splitlines()) if len(row) > 1]


def running(image: str | None = None, pid: int | None = None) -> bool:
    """Whether a process with this image name (or pid) runs. A tasklist that fails counts as "still running": a wrong
    "ended" would start Docker on a disk being compacted, a wrong "running" only waits for the deadline."""
    rows = tasklist_rows(f"IMAGENAME eq {image}" if image else f"PID eq {pid}")
    if rows is None:
        return True
    return any(row[0].lower() == image.lower() if image else row[1] == str(pid) for row in rows)


def wait_gone(alive, limit: int, what: str, log, clock, sleep) -> bool:
    """Waits while `alive()`, at most `limit` seconds. True when it ended."""
    deadline = clock() + limit
    while alive():
        if clock() >= deadline:
            log(f"RESTORE {what} still running after {limit // 60} minutes; going on anyway")
            return False
        sleep(POLL)
    return True


def wait_for_shrink(after: int | None, log, is_running=running, clock=time.monotonic, sleep=time.sleep) -> bool:
    """Waits for the shrink process (if given, at most SHRINK_MAX), then for diskpart (at most WAIT_MAX from then).

    diskpart's 25 minutes count from the end of the shrink, not from now: the shrink may first wait 20 minutes for
    jobs. True when both ended."""
    shrink_ended = not after or wait_gone(lambda: is_running(pid=after), SHRINK_MAX, "the shrink", log, clock, sleep)
    return wait_gone(lambda: is_running(image="diskpart.exe"), WAIT_MAX, "diskpart", log, clock, sleep) and shrink_ended


def claim(path: pathlib.Path | None = None) -> bool:
    """True for the first caller per shrink only."""
    try:
        os.close(os.open(path or CLAIM, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except FileExistsError:
        return False
    except OSError:
        return True  # can't write the claim (a full disk): restoring twice beats not restoring
    return True


def wait_for_docker(look, clock, sleep) -> bool:
    deadline = clock() + DOCKER_WAIT
    while look() != "ok":
        if clock() >= deadline:
            return False
        sleep(POLL)
    return True


def restore(push, log, look=docker_guard.probe, run_task=docker_guard.schtask,
            launch_docker=docker_guard.start_docker, clock=time.monotonic, sleep=time.sleep) -> str:
    """Starts Docker, clears the planned pause, starts the runners and pushes once. Returns "restored" or "already"."""
    if not claim():
        log("RESTORE already done for this shrink")
        return "already"
    launched = look() == "ok" or launch_docker()
    docker_ok = launched and wait_for_docker(look, clock, sleep)
    st = docker_guard.load(log)
    wanted = st.get("runners") or list(docker_guard.TASKS)
    if st.get("paused_by") == "plan":
        cleared = docker_guard.save({}, log)
    else:
        cleared = True  # nothing to clear; a pause the Docker guard set itself stays its own
    started = docker_guard.start_runners(wanted, run_task, log)
    missed = [name for name in wanted if name not in started]
    docker_note = ("Docker works" if docker_ok else "Docker was started but doesn't answer yet" if launched
                   else "Docker Desktop could not be started: start it by hand")
    push("ARVEX office back after the shrink", f"{docker_note}. Runners {', '.join(started) or 'none'} started"
         + (f", {', '.join(missed)} could not be started: start them by hand" if missed else "")
         + ("" if cleared else ". The planned pause could not be cleared (is the disk full?): run "
                               "docker_guard.py resume") + ".")
    log(f"RESTORE docker ok {docker_ok}, started {started}, not started {missed}, pause cleared {cleared}")
    return "restored"


def log_line(msg: str) -> None:
    print(time.strftime("%Y-%m-%d %H:%M:%S"), msg, flush=True)


def notify(title: str, msg: str) -> None:
    try:
        subprocess.run([sys.executable, str(HERE / "notify.py"), "--title", title, "--high", msg], cwd=HERE,
                       capture_output=True, timeout=60, creationflags=NO_WINDOW)
    except (subprocess.TimeoutExpired, OSError) as e:
        log_line(f"RESTORE push failed: {type(e).__name__}")


def main(argv: list[str], push=notify, log=log_line, is_running=running, clock=time.monotonic, sleep=time.sleep,
         **steps) -> str:
    """The detached entry point. `steps` are restore()'s look, run_task and launch_docker, for tests."""
    after = int(argv[argv.index("--after") + 1]) if "--after" in argv else None
    wait_for_shrink(after, log, is_running, clock, sleep)
    return restore(push, log, clock=clock, sleep=sleep, **steps)


if __name__ == "__main__":
    main(sys.argv[1:])
