"""Docker's daily upkeep (#1691): the safe prunes once a day, however much room C: has.

#1619 pruned only when C: was under 25 GB free. Above that, Docker's build cache and dangling images kept growing,
and Docker's disk file (`docker_data.vhdx`) grew with them. That file never gives space back to C: by itself, only
when it is compacted (`shrink.py`, #1650): on 23 Nov (#1987) it was 95 GB with about 57 GB of it in use. So the
watch now runs the same two prunes (disk_docker.PRUNES: build cache unused for 3 days, dangling images; never
volumes, containers or used images) once every 24 hours. What Docker can rebuild is then removed before it piles up,
and the disk file stops growing from it. It does not shrink a file that is already big: that is still the compact.

Safe with a nearly full disk: it writes only its small state file, through state_file.py, and pulls nothing. When a
prune fails (Docker stopped or hanging) it tries again after 6 hours and pushes once, until a run works again. When
its state can't be saved it doesn't prune, so a full disk can't make it prune (up to 4 minutes) every round. While
the Docker guard has the office paused (a shrink, a disk pause: runner_pause.py) it waits, since Docker may be
stopped on purpose.

disk_watch.check() calls daily() each Delivery Lead round; tests pass the Docker call, push, log and clock in.
"""
from __future__ import annotations

import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
STATE = HERE / "disk_upkeep_state.json"
EVERY = 24 * 60 * 60
RETRY = 6 * 60 * 60  # after a failed prune: a hung Docker costs up to 2 x 120 s, so not every round

sys.path.insert(0, str(HERE))
import state_file  # noqa: E402 - next to this file
from disk_docker import PRUNES, docker_run, prune  # noqa: E402
from runner_pause import runners_may_run  # noqa: E402


def _time(value) -> float | None:
    return None if isinstance(value, bool) or not isinstance(value, int | float) else float(value)


def daily(run=docker_run, push=None, log=print, now: float | None = None, may_run=None) -> str:
    """Returns "" (not due yet, or the Docker guard has paused the office), "pruned", "failed" (a prune didn't
    work) or "quiet" (state not saved, no prune)."""
    now = time.time() if now is None else now
    st = state_file.load(STATE, log)
    due = _time(st.get("next"))
    if due is not None and now < due <= now + EVERY:  # a `next` further out was saved under a wrong clock: due now
        return ""
    ok, why = (may_run or runners_may_run)(log=log)
    if not ok:  # a shrink or a disk pause may have stopped Docker on purpose: not a failed prune, try next round
        log(f"DISK UPKEEP waits: {why}")
        return ""
    told = st.get("told") is True
    if not state_file.save(STATE, {"next": now + RETRY, "told": told}, log):  # before the prune: see the docstring
        log("DISK UPKEEP could not save its state, skipped")
        return "quiet"
    worked = prune(run)
    if worked == len(PRUNES):
        state_file.save(STATE, {"next": now + EVERY, "told": False}, log)
        log(f"DISK UPKEEP pruned Docker's old build cache and dangling images ({worked} of {len(PRUNES)} steps)")
        return "pruned"
    log(f"DISK UPKEEP prune failed: {worked} of {len(PRUNES)} steps worked, trying again in 6 hours")
    if push and not told:
        try:
            push("ARVEX office: Docker clean-up failed",
                 f"The daily prune of Docker's old build cache worked for {worked} of {len(PRUNES)} steps. Until it "
                 "works, Docker's disk file can grow and fill C:. Is Docker Desktop running? It tries again every "
                 "6 hours and tells you again only after it has worked once.")
        except Exception as e:  # noqa: BLE001 - a failed push must not stop the round
            log(f"DISK UPKEEP push failed: {type(e).__name__}")
            return "failed"
        state_file.save(STATE, {"next": now + RETRY, "told": True}, log)
    return "failed"
