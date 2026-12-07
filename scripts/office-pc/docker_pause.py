"""The Docker guard's round, its planned pause and resume (#1533, #1650), moved out of docker_guard.py (#1778).

`dg` is docker_guard.py's globals (module_view.ModuleView), read when used, so a patched `docker_guard.STATE` (through
load and save) or `WAIT_IDLE` still takes effect. docker_guard.py keeps a function of the same name for each of these.
"""
from __future__ import annotations

import sqlite3
import sys
import time

import office_resume  # sits next to this file; docker_guard.py puts the folder on sys.path (#2387)


def end_plan(dg, st: dict, push, log, now: float, look, run_task, free_disk, launch_docker) -> str:
    """#1650: a planned pause pushes once at REMIND and ends by itself at EXPIRE, unless the disk is low.

    Each push goes only once its state is saved: a save that fails (a full disk, #1647) would repeat it every round.
    digest_guard already pushes about a full disk."""
    age = now - st.get("since", now)
    if age < dg.REMIND:
        return "waiting"
    wanted = st.get("runners") or list(dg.TASKS)
    # #2387: asked only when a push or the end is due, not each round in between (one PowerShell call per runner)
    if (not st.get("reminded") or age >= dg.EXPIRE) and not office_resume.not_resumed(
            wanted, dg.runners_up(), dg.drain_marks(now), dg.tasks_off()):
        # every runner runs, drains nothing and has its task enabled again (started by hand): the flag is stale
        if dg.save({}, log):
            dg.release_runners(run_task, log)  # #1687: the pause disabled the tasks; a logon must start them again
            log(f"DOCKER GUARD planned pause flag cleared: {', '.join(wanted)} running, so no 'still paused' push")
        return "stale"
    hours = f"{age / 3600:.1f} hours"

    def saved(new: dict) -> bool:
        if dg.save(new, log):
            return True
        log("DOCKER GUARD planned pause state not saved, so no push this round")
        return False

    if age < dg.EXPIRE:
        if not st.get("reminded") and saved({**st, "reminded": True}):
            push("ARVEX office still paused", f"The runners have been stopped by a planned pause for {hours}. Run "
                 "docker_guard.py resume when the Docker work is done; otherwise the office ends it at 2 hours.")
            log("DOCKER GUARD planned pause on for 60 minutes: pushed Dilshan")
        return "waiting"
    free = free_disk()
    if free is not None and free < dg.digest_guard.DISK_LOW_GB:
        if not st.get("kept_low") and saved({**st, "reminded": True, "kept_low": True}):
            push("ARVEX office still paused", f"A planned pause has been on for {hours}, but only {free:.0f} GB is "
                 "free on C:, so the runners stay stopped. Free some space; the office then ends the pause itself.")
            log(f"DOCKER GUARD planned pause kept after {hours}: {free:.1f} GB free")
        return "waiting"
    state = look()
    if state != "ok":
        launched = state == "slow" or launch_docker()  # a slow Docker is busy, not down: no second Docker Desktop
        note = ("Docker is slow to answer" if state == "slow" else "Docker isn't working: " + (
            "I started Docker Desktop" if launched else "Docker Desktop could not be started, start it by hand"))
        # the unplanned path below starts the runners once Docker answers, so no job fails on a Docker still starting
        if saved({"paused_by": "guard", "since": now, "first_dead": now, "runners": wanted}):
            push("ARVEX office: planned pause ended", f"A planned pause was on for {hours}, so I ended it. {note}. "
                 "The runners start when Docker answers.")
        log(f"DOCKER GUARD planned pause ended after {hours} with Docker {state}; Docker Desktop started: {launched}")
        return "expired"
    if not saved({}):  # #1687: cleared before any start, or a starting wrapper still reads the pause and skips
        return "waiting"
    started = dg.start_runners(wanted, run_task, log)
    missed = [name for name in wanted if name not in started]
    push("ARVEX office: planned pause ended", f"A planned pause was on for {hours}, so I ended it. Runners "
         f"{', '.join(started) or 'none'} started"
         + (f", {', '.join(missed)} could not be started: start them by hand" if missed else "") + ".")
    log(f"DOCKER GUARD planned pause ended after {hours}: started {started}, not started {missed}")
    return "expired"


def restart(dg, log) -> None:
    """Ask Docker Desktop to restart (#2137); it takes minutes, so this never waits for it."""
    try:
        dg.restart_docker()
        log("DOCKER GUARD asked Docker Desktop to restart")
    except OSError as err:
        log(f"DOCKER GUARD could not restart Docker Desktop: {type(err).__name__}")


def check(dg, call, push, log, now: float | None, look, db_path: str, run_task, run_docker, free_disk,
          launch_docker) -> str:
    """One Delivery Lead round. Returns "", "seen", "paused", "stop failed", "resumed", "waiting", "expired" or
    "stale" (a planned pause while every runner runs: cleared, no push, #2387)."""
    now = time.time() if now is None else now
    st = dg.load(log, push)
    if st.get("paused_by") == "plan":
        return dg.end_plan(st, push, log, now, look, run_task, free_disk, launch_docker)
    if st.get("paused_by") == "guard":
        if look() != "ok":
            # #2137: still down, so one more Docker Desktop restart each RESTART_GAP (Dilshan, 23 Nov: without asking)
            if now - st.get("restarted", st.get("since", now)) >= dg.RESTART_GAP and dg.save({**st, "restarted": now}, log):
                restart(dg, log)
            return "waiting"
        wanted = st.get("runners") or []
        if not dg.save({}, log):  # #1687: cleared before the start, so a starting wrapper doesn't read the pause
            return "waiting"
        started = dg.start_runners(wanted, run_task, log)
        missed = [name for name in wanted if name not in started]
        note = dg.rerun_report(call, db_path, dg.rerun_from(st, now))
        push("ARVEX office back on", f"Docker works again. Runners {', '.join(started) or 'none'} started"
             + (f", {', '.join(missed)} could not be started: start them by hand" if missed else "")
             + f"; {note}")
        log(f"DOCKER GUARD back on: started {started}, not started {missed}; {note}")
        return "resumed"
    seen = look()
    if seen != "dead":
        if st.get("first_dead"):
            dg.save({}, log)  # it answered (even slowly): the earlier refusal was a blip
        if seen == "ok":  # a slow Docker gets no more calls this round
            dg.watch_networks(push, log, now, db_path, run_docker)
        return ""
    first = st.get("first_dead")
    if not first:
        dg.save({"first_dead": now}, log)
        log("DOCKER GUARD Docker refused once; the office pauses if it still does in 5 minutes")
        return "seen"
    if now - first < dg.CONFIRM:
        return "seen"
    stopped = dg.stop_runners(run_task, log)
    if not stopped:
        dg.release_runners(run_task, log)  # #1687: nothing is paused, so no task stays disabled
        if not st.get("stop_failed"):
            push("ARVEX office: Docker is down", "Docker isn't working on DILSHAN and the runners could not be "
                                                 "stopped, so their jobs keep failing. Stop the tasks "
                                                 f"{' and '.join(dg.TASKS.values())} by hand.")
            log("DOCKER GUARD Docker refused but schtasks /End failed for every runner")
        dg.save({**st, "stop_failed": True}, log)  # tries again next round, pushes only once
        return "stop failed"
    saved = dg.save({"paused_by": "guard", "since": now, "first_dead": first, "runners": stopped}, log)
    push("ARVEX office paused", f"Docker isn't working on DILSHAN, so runners {', '.join(stopped)} are "
                                "stopped. Jobs wait instead of failing. They start again when Docker works.")
    log(f"DOCKER GUARD paused: Docker refused since {int((now - first) // 60)} min, stopped {stopped}")
    if saved:  # #2137: an unsaved pause pauses again next round, which must not restart Docker Desktop every round
        restart(dg, log)
    return "paused"


def pause(dg, db_path: str, run_task) -> None:
    db = sqlite3.connect(db_path, uri=True, timeout=20)
    deadline = time.time() + dg.WAIT_IDLE
    while dg.busy(db) and time.time() < deadline:
        print(f"{dg.busy(db)} job(s) still running on {', '.join(dg.TASKS)}; waiting...", flush=True)
        time.sleep(20)
    left = dg.busy(db)
    stopped = dg.stop_runners(run_task, print)
    if not stopped:
        dg.release_runners(run_task, print)  # #1687: nothing is paused, so no task stays disabled
        print(f"Could not stop {' or '.join(dg.TASKS.values())}, so nothing is paused. Check the tasks in Task "
              "Scheduler before stopping Docker.")
        sys.exit(1)
    if not dg.save({"paused_by": "plan", "since": time.time(), "runners": stopped}, print):
        # #1647: with no saved pause the guard would never remind Dilshan or start these runners again
        print(f"Stopped {', '.join(stopped)}, but the pause was not saved (is the disk full?). Run docker_guard.py "
              "resume when the Docker work is done; the guard won't start them by itself.")
        sys.exit(1)
    missed = [name for name in dg.TASKS if name not in stopped]
    print(f"Paused: stopped {', '.join(stopped)}"
          + (f"; could not stop {', '.join(missed)}" if missed else "")
          + (f" ({left} job(s) were still running; resume re-runs them)." if left else "."))


def resume(dg, call, db_path: str, look, run_task) -> None:
    st = dg.load()
    if look() != "ok":
        print("Docker isn't working yet, so the runners stay stopped. Start Docker Desktop and run resume again.")
        sys.exit(1)
    wanted = st.get("runners") or list(dg.TASKS)
    if not dg.save({}, print):  # #1687: cleared before the start, so a starting wrapper doesn't read the pause
        print("Could not clear the pause (is the disk full?), so no runner was started. Free some space and run "
              "resume again.")
        sys.exit(1)
    started = dg.start_runners(wanted, run_task, print)
    missed = [name for name in wanted if name not in started]
    note = dg.rerun_report(call, db_path, dg.rerun_from(st, time.time()))
    print(f"Resumed: started {', '.join(started) or 'nothing'}"
          + (f"; could not start {', '.join(missed)}, start them by hand" if missed else "") + f"; {note}")
