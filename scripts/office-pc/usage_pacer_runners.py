"""The usage pacer's runner change (#2289, PR 2b): step 3 opens DILSHAN's runners to full, leaving step 3 puts them
back to light. Called from usage_pacer_step.check after the ladder has moved.

It acts only when the step crosses 3, never on every round: up to 3 starts full mode, down from 3 (the gap closed,
the pacer went off, or 9:00 on a weekday capped it at 2) starts light mode. The change goes through
runner_mode_async (a detached gentle_runner.py, so the round never waits for a drain, and running jobs always finish).
If DILSHAN was already in full mode before step 3 (gentle_runner's state file), stepping down outside weekday 9-5
leaves it full, as it was; in work hours it always goes light (Dilshan's rule).

A change that must wait (a drain under way, a Docker guard pause) or fails to start stays "pending" in the ladder's
state and is tried again each round until it starts or a newer change replaces it; the step itself always stands.
Step 2 changes nothing: PRIVATE's runners can't be reached from DILSHAN yet (heartbeat.py), and the log says so.
The log lines hold runner names, a mode and an error type only.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import runner_mode_async  # noqa: E402  (light and full mode without waiting)
import runner_windows  # noqa: E402  (DILSHAN's runners)
import usage_pacer_ladder as ladder  # noqa: E402  (the step that opens DILSHAN, and its work hours)

NAMES = sorted(runner_windows.RUNNERS)  # DILSHAN-2 and DILSHAN-3
MODE = runner_mode_async  # the real light/full helper; tests pass a fake to follow()


def _wanted(was: int, now_step: int, state: dict, now: datetime, mode) -> str | None:
    """The mode a step change asks for ("full", "light" or None), noting the mode before step 3 in `state`."""
    top = ladder.DILSHAN_STEP
    if was < top <= now_step:
        try:
            state["before"] = mode.current_mode()
        except Exception:  # noqa: BLE001 - not known: stepping down goes to light, the safe side
            state["before"] = None
        return "full"
    if now_step < top <= was:
        before = state.pop("before", None)
        return None if before == "full" and not ladder.dilshan_light(now) else "light"
    return state.get("pending")


def follow(old: object, new: dict, now: datetime, log, mode=MODE, guards: list[str] | tuple = ()) -> dict:
    """The ladder's new state with the runner change made (or kept pending). `old` is the state before this check;
    `guards` the ladder's guards that apply now: they hold a pending full mode too (the battery guard's light stays)."""
    was = ladder.saved(old)[0]
    state = {**new, **{k: old[k] for k in ("before", "pending") if isinstance(old, dict) and old.get(k)}}
    want = _wanted(was, new["step"], state, now, mode)
    state.pop("pending", None)
    if want not in ("full", "light"):
        return state
    state["pending"] = want
    if want == "full" and guards:
        log(f"usage pacer: runner change to full waits: held by {guards[0]}")
        return state
    try:
        started = (mode.undrain if want == "full" else mode.drain)(NAMES)
    except Exception as err:  # noqa: BLE001 - the step stands; tried again next round
        log(f"usage pacer: runner change failed: {type(err).__name__}")
        return state
    if started:
        state.pop("pending")
        log(f"usage pacer: {', '.join(started)} to {want} mode (started; running jobs finish)")
    else:
        try:
            why = mode.held(NAMES, mode=want) or "not started"
        except Exception as err:  # noqa: BLE001 - only the reason is missing
            why = f"not started ({type(err).__name__})"
        log(f"usage pacer: runner change to {want} waits: {why}")
    return state
