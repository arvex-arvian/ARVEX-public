r"""Light and full mode for the office runners (#1617): change how many jobs run at once without cutting any off.

On 13 Nov, 74 of 200 Claude jobs were cut off mid-way between 6:30 and 10:30am and about 40% of that usage was lost.
Ten of them were stopped by hand to free the laptop for Dilshan's work. A job that is cut off has used its tokens for
nothing.

    python gentle_runner.py light --capacity 3     # Dilshan's work hours: fewer jobs at once
    python gentle_runner.py full --capacity 10     # back to full speed
    python gentle_runner.py status

`--capacity N` is the number of jobs each runner takes at once; `--runners DILSHAN-2` limits it to one runner.

How a change goes, per runner:
1. If the runner's config already says N and the mode is already set, nothing happens (running `light` twice is safe).
2. The new capacity is written to the runner's config.yaml. The running runner does not read it until it restarts.
3. The runner gets Ctrl+C. act_runner then takes no new job and waits for its running jobs to finish (its
   `shutdown_timeout`, 2 hours in config.yaml) before it exits. Nothing here stops a job container or force-stops a
   process: this script only asks, then waits.
4. When the runner has exited, its scheduled task is started again and picks up the new capacity.

If the runner still has jobs at the limit (2 hours and 5 minutes), the script says so, leaves the runner running,
records it as "pending" (the health page shows it red) and exits with 1. It never forces anything. Rerun the same
command later: a runner marked pending gets the Ctrl+C and restart again, even though its config already has the
new capacity. Or start the task by hand once the runner has exited.

Limits: the runner's own shutdown_timeout (2h) ends with act_runner cancelling any job still running, so "no job is
cut off" holds for jobs shorter than that; raise shutdown_timeout in config.yaml for longer ones. A runner that has
had Ctrl+C takes no new job while it drains, so its capacity is 0 (not the new number) until it has restarted.

The mode and capacities are kept in C:\gitea\office-tools\light_mode_state.json (the path guard_status.py
reads, wherever this script runs from); the health page reads it for its "Runner mode" row. No tokens or ticket text go in it.

While a runner drains (#1703), the file also holds `"draining": {"DILSHAN-2": <until, epoch seconds>}`, written
before the Ctrl+C and dropped as soon as this runner's change ends, before the next runner starts. runner_guard.py
counts it as a planned pause, so a drain that leaves the runner quiet is not pushed as "offline". The end time (the
wait plus DRAIN_MARGIN) means a script that is killed mid-wait hides the runner for at most that long, and a mark
further ahead than that counts as no mark; after that a runner that is down is red again.
The office alarm still restarts a runner that is down during a drain: the mark only quiets the guard.

Not covered here, by decision (#1617): making the tailnet name resolve to this PC for the runners and their job
containers. It changes the machine's network and the runner address, so Dilshan decides.

Windows only for the real runner calls (Ctrl+C, schtasks, process list); the logic is tested with fakes.

The Windows calls sit in runner_windows.py and one runner's change in runner_change.py, next to this file (#1778).
WAIT, POLL, CAPACITY and RUNNERS are imported from there: patching them on this module does not change what
change_runner or Windows use, so patch runner_change or runner_windows too.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # loaded by file path, not as a package
import state_file  # noqa: E402 - sits next to this file
from runner_change import CAPACITY, POLL, WAIT, change_runner, current_capacity, with_capacity  # noqa: E402,F401 - #1778
from runner_mode_async import drain, undrain  # noqa: E402,F401 - #2289: light/full without waiting, for a round
from runner_windows import NO_WINDOW, RUNNERS, Windows  # noqa: E402,F401 - sits next to this file (#1778)

STATE = pathlib.Path(r"C:\gitea\office-tools\light_mode_state.json")  # the same path guard_status.py reads
DRAIN_MARGIN = 15 * 60  # a drain mark outlives the wait by this much: the restart's time to check in again


def load(path: pathlib.Path | None = None) -> dict:
    return state_file.load(path or STATE)


def save(st: dict, path: pathlib.Path | None = None) -> None:
    state_file.save(path or STATE, st)


def live_drains(st: dict, now: float) -> dict[str, int]:
    """The `draining` marks whose end time is still ahead, but no further than WAIT + DRAIN_MARGIN (a hand-edited or
    badly written far-off time must not hide an outage for good); anything malformed is no mark. runner_guard.py and
    guard_status.py read the marks through this too, so the guard and the health page agree."""
    marks = st.get("draining") if isinstance(st, dict) else None
    if not isinstance(marks, dict):
        return {}
    return {n: int(u) for n, u in marks.items()
            if isinstance(n, str) and isinstance(u, (int, float)) and not isinstance(u, bool)
            and now < u <= now + WAIT + DRAIN_MARGIN}


def mark_draining(name: str, now: float, path: pathlib.Path | None = None) -> None:
    """Records that `name` drains on purpose (#1703), before it gets the Ctrl+C. It ends by itself after the wait."""
    st = load(path)
    st["draining"] = {**live_drains(st, now), name: int(now + WAIT + DRAIN_MARGIN)}
    save(st, path)


def clear_draining(name: str, now: float, path: pathlib.Path | None = None) -> None:
    """Drops `name`'s mark as soon as its own change ends (restarted, pending, failed or an error), so a runner that
    does not come back is red again while the next runner in the same run still drains."""
    st = load(path)
    marks = live_drains(st, now)
    marks.pop(name, None)
    if (st.get("draining") or {}) != marks:
        st["draining"] = marks
        save(st, path)


def set_mode(mode: str, capacity: int, names: list[str], win, say=print, state_path: pathlib.Path | None = None,
             sleep=time.sleep, clock=time.monotonic, wall=time.time) -> int:
    """Applies `mode` to the named runners. Returns the exit code: 0 all done, 1 something is pending or failed."""
    st = load(state_path)
    was_pending = set(st.get("pending") or [])

    def on_drain(name: str) -> None:
        mark_draining(name, wall(), state_path)

    results = {}
    for name in names:
        try:
            results[name] = change_runner(name, capacity, win, say, sleep, clock, name in was_pending, on_drain)
        finally:  # this runner's drain is over before the next runner's starts (#1703)
            clear_draining(name, wall(), state_path)
    st = load(state_path)  # fresh: another run may have saved while this one waited
    caps = dict(st.get("capacity") or {})
    pending = set(st.get("pending") or []) - set(names)
    for name, result in results.items():
        if result in ("restarted", "unchanged"):
            caps[name] = capacity
        elif result == "pending":
            pending.add(name)
    # this run's drains are over (restarted, or given up and red as "pending"); another run's live marks stay
    drains = {n: u for n, u in live_drains(st, wall()).items() if n not in names}
    save({"mode": mode, "capacity": caps, "pending": sorted(pending), "at": int(time.time()), "draining": drains},
         state_path)
    bad = [n for n, r in results.items() if r in ("pending", "failed")]
    if bad:
        say(f"{mode.capitalize()} mode is NOT complete for {', '.join(bad)} (see above).")
        return 1
    say(f"{mode.capitalize()} mode: {', '.join(f'{n} {capacity}' for n in names)} job(s) at once.")
    return 0


def main(argv: list[str] | None = None, win=None) -> int:
    ap = argparse.ArgumentParser(description="Light and full mode for the office runners, without cutting off jobs.")
    ap.add_argument("what", choices=["light", "full", "status"])
    ap.add_argument("--capacity", type=int, help="jobs at once per runner (1 to 50)")
    ap.add_argument("--runners", default=",".join(RUNNERS), help="comma-separated runner names")
    args = ap.parse_args(argv)
    if args.what == "status":
        print(json.dumps(load() or {"mode": None}))
        return 0
    names = [n.strip() for n in args.runners.split(",") if n.strip()]
    unknown = [n for n in names if n not in RUNNERS]
    if unknown or not names:
        print(f"Unknown runner(s): {', '.join(unknown) or 'none given'}. Known: {', '.join(RUNNERS)}.")
        return 2
    if args.capacity is None or not 1 <= args.capacity <= 50:
        print("Give --capacity N, the jobs at once per runner, from 1 to 50.")
        return 2
    return set_mode(args.what, args.capacity, names, win or Windows())


if __name__ == "__main__":
    sys.exit(main())
