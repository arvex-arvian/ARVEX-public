r"""Resume after a planned pause, one runner at a time (#2387).

On 4 Dec, after the 100% pause and the "go super fast" resume, the resume cleared the planned-pause flag only at the
very end, after every old job had finished. DILSHAN-3 was still draining 5 jobs, so the flag stayed on, the office
said "still paused", and DILSHAN-3 was not started again until Dilshan did it by hand.

So a resume here:
1. clears the planned pause first (docker_guard_state.json, as `docker_guard.py resume` does, #1687). If that fails it
   says so and starts nothing: a starting wrapper (runner_start.py) would read the pause and skip anyway;
2. starts each paused runner the moment its own act_runner process is gone. A runner that is already stopped starts
   at once; one still finishing its jobs (a gentle Ctrl+C) is checked every POLL seconds and started when it exits.
   It never waits for every runner before it starts any of them, and it gives up on one after runner_change.WAIT.
   The first start re-enables every runner's task (docker_guard.start_runners, #1687), so a runner still draining
   gets its logon trigger back then; only its /Run waits for its process to be gone.
3. looks at the guard state again before each start (lesson 30): a Docker or disk pause that began while it waited
   is never undone. It starts nothing more, names the runners it left, and exits 1.

`not_resumed` is what the "office still paused" push asks first (docker_pause.end_plan): the flag is stale only
when every runner has an act_runner process, no live drain mark (stopping on purpose is not running) and a task the
pause no longer holds (not disabled). A runner draining for the pause, or stopped with its mark still live, keeps
the push. The gentle stop itself (runner_windows.Windows.ctrl_c) gives its helper its own std handles, so a
background shell with no console no longer fails with WinError 6 (an invalid inherited handle), and
runner_change.change_runner reports "could not ask it to stop" if the helper still fails.

The pause/resume scripts in C:\gitea\office-tools run:
    python office_resume.py [--runners DILSHAN-2,DILSHAN-3]
Without --runners it starts the runners the pause recorded (or all of docker_guard.TASKS). It refuses while the
Docker guard holds the runners for Docker or the disk: `docker_guard.py resume` checks Docker first.
"""
from __future__ import annotations

import argparse
import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # loaded by file path, not as a package
import state_file  # noqa: E402 - sits next to this file
from runner_change import WAIT  # noqa: E402 - the runner's own shutdown_timeout plus a margin

POLL = 15  # seconds between looks at a draining runner


def resume_each(names: list[str], clear, alive, start, say=print, sleep=time.sleep, clock=time.monotonic,
                wait: float = WAIT, held=lambda: "") -> int:
    """Clears the pause, then starts each of `names` as soon as `alive(name)` is False. 0: all started, else 1.

    `alive(name)` raising RuntimeError means "can't tell": the runner is looked at again next poll, never started
    blind and never taken as gone. `held()` names a pause that is on now ("" for none); it is asked before each
    start, so a Docker or disk pause that began while this waited stops every start still to come."""
    if not clear():
        say("Could not clear the planned pause (is the disk full?), so no runner was started. Free some space and "
            "run resume again.")
        return 1
    say("Planned pause cleared.")
    left, started, failed, unsure = list(names), [], [], set()
    deadline = clock() + wait
    pause = ""
    while True:
        for name in list(left):
            try:
                if alive(name):
                    continue
            except RuntimeError as err:
                if name not in unsure:  # once per runner, not every poll for two hours
                    say(f"{name}: can't tell if it still runs ({err}); looking again every {POLL} s.")
                    unsure.add(name)
                continue
            pause = held()
            if pause:
                break
            left.remove(name)
            if start(name):
                started.append(name)
                say(f"{name}: started.")
            else:
                failed.append(name)
                say(f"{name}: its task did not start. Start it by hand.")
        if pause or not left or clock() >= deadline:
            break
        sleep(POLL)
    if pause:
        say(f"A new pause is on ({pause}), so {', '.join(left)} {'was' if len(left) == 1 else 'were'} not started. "
            "Check them again once that pause has ended.")
    else:
        for name in left:
            say(f"{name}: still finishing its jobs after {wait // 60:.0f} minutes, so it was not started. Start it "
                "by hand once it has stopped.")
    say(f"Resumed: started {', '.join(started) or 'nothing'}"
        + (f"; not started {', '.join(failed + left)}" if failed or left else "") + ".")
    return 0 if not failed and not left else 1


def runners_up() -> list[str] | None:
    """Runners with an act_runner process now; None when the process list can't be read. docker_guard re-exports it,
    so a test patches `docker_guard.runners_up`."""
    try:
        import runner_windows
    except ImportError:  # not copied next to this file: can't tell, so the "still paused" push still comes
        return None
    return runner_windows.running()


def drain_marks(now: float) -> dict:
    """gentle_runner's live drain marks (#1703): a runner that finishes its jobs on purpose is not stopped."""
    try:
        import gentle_runner  # here: it imports runner_mode_async and the pacer's ladder, not needed for a resume
    except ImportError:
        return {}
    return gentle_runner.live_drains(state_file.load(gentle_runner.STATE, read_only=True), now)  # gentle_runner's file


def tasks_off() -> list[str] | None:
    """Runners whose scheduled task is disabled, so the pause still holds it; None when the tasks can't be read."""
    try:
        import runner_windows
    except ImportError:
        return None
    return runner_windows.disabled()


def not_resumed(names: list[str], up: list[str] | None, drains, off: list[str] | None) -> list[str]:
    """The runners of `names` the pause still holds: no act_runner process (`up`), a live drain mark (stopping on
    purpose, also once its process is gone) or a disabled task (`off`). Only [] means the flag is stale.

    `up` or `off` None means it could not be read: every runner counts as held, so the push still comes."""
    if up is None or off is None:
        return list(names)
    return [name for name in names if name not in up or name in drains or name in off]


def main(argv: list[str] | None = None, dg=None, win=None, say=print) -> int:
    ap = argparse.ArgumentParser(description="Clear the planned pause, then start each runner as soon as it is free.")
    ap.add_argument("--runners", help="comma-separated runner names (default: the ones the pause stopped)")
    args = ap.parse_args(argv)
    if dg is None:
        import docker_guard as dg
    st = dg.load(say)
    if st.get("paused_by") not in (None, "plan"):
        say(f"The Docker guard holds the runners ({st.get('paused_by')}), so nothing was started. Run "
            "docker_guard.py resume, which checks Docker first.")
        return 1
    names = [n.strip() for n in args.runners.split(",") if n.strip()] if args.runners else (
        st.get("runners") or list(dg.TASKS))
    unknown = [n for n in names if n not in dg.TASKS]
    if unknown or not names:
        say(f"Unknown runner(s): {', '.join(unknown) or 'none given'}. Known: {', '.join(dg.TASKS)}.")
        return 2
    if win is None:
        from runner_windows import Windows
        win = Windows()
    return resume_each(names, lambda: dg.save({}, say), lambda n: win.find_pid(n) is not None,
                       lambda n: bool(dg.start_runners([n], dg.schtask, say)), say,
                       held=lambda: str(dg.load(say, read_only=True).get("paused_by") or ""))


if __name__ == "__main__":
    sys.exit(main())
