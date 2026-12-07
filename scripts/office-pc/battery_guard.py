"""Battery guard (#1655): a laptop running the office never goes to sleep on battery without warning.

On 14 Nov at 4:18pm DILSHAN went to sleep with "Sleep Reason: Battery": it was unplugged and ran low, then hibernated
until Dilshan opened it 28 hours later. No push went out before it slept. So, every round:

- Off the charger: one push ("Plug in DILSHAN: on battery, 62%"). Then one push at 50% or lower and one at 25% or
  lower, each once per discharge and at most one push a round (a first reading already low says so in the one push).
- At 15% or lower: the runners go to fewer jobs at once and running ones finish (`pause`, #1617's light mode: no
  `docker stop`, no kill), with one push. Without a `pause` the push says pausing is needed. DILSHAN has one through
  gentle_runner.py's non-blocking drain/undrain (#2289); PRIVATE has none for now: heartbeat.py passes no pause
  (wiring PRIVATE's own runners is a follow-up to #1655; copying gentle_runner.py there is not enough).
- Back on the charger: one "back on power" push, only if a battery push went out, and the runners this guard paused
  start again (`resume`). Never while the Docker guard holds a pause (a planned one by Dilshan, or a Docker outage):
  the runners stay with that pause, and this guard tries again next round. It never writes docker_guard_state.json.

The reading is `GetSystemPowerStatus` through ctypes: no PowerShell, no subprocess, under 1 ms. No battery (a
desktop) or an unknown value (some drivers say 255 while docking) means "do nothing this round", never "on battery".
A push that fails is not counted as told, so the next round sends it again; the round never crashes.

Run by the Delivery Lead on DILSHAN and by `heartbeat.py watch --self-name PRIVATE` on PRIVATE. By hand:
    python battery_guard.py --name DILSHAN --dry-run   # the reading and what a round would do; changes nothing
"""
from __future__ import annotations

import argparse
import copy
import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import state_file  # noqa: E402 - sits next to this file, on PRIVATE too
from battery_power import Power, _Status, parse, read  # noqa: E402,F401 - next to this file, on PRIVATE too (#1779)

STATE = HERE / "battery_guard_state.json"  # its own file: the Delivery Lead rewrites its state at the end of a round
DOCKER_STATE = HERE / "docker_guard_state.json"  # read only: a pause there is never undone by this guard
LEVELS = (50, 25)  # a push each, once per discharge
PAUSE_AT = 15  # runners stop taking jobs; at 1-2% a minute that leaves about 7-15 minutes before Windows sleeps
TITLE = "ARVEX office: battery"


def judge(p: Power | None, st: dict, name: str) -> list[tuple[str, str]]:
    """The actions for this reading: ("push", text), ("pause", text) or ("resume", text). A pause or resume text is
    pushed with the outcome added (empty: no push). Updates `st` as if every action worked."""
    if p is None:
        return []
    told = st.setdefault("told", [])
    if p.on_ac:
        # "back" only after a battery push went out (on_battery is saved only then); a pause left from before a sleep
        # is resumed quietly
        back = f"{name} is back on power ({p.percent}%)." if st.get("on_battery") else ""
        st["on_battery"], st["told"] = False, []
        if st.get("paused_by") == "battery":
            return [("resume", back)]
        return [("push", back)] if back else []
    first = not st.get("on_battery")
    st["on_battery"] = True
    new = [level for level in (*LEVELS, PAUSE_AT) if p.percent <= level and level not in told]
    if not new and not first:
        return []
    told += new
    if PAUSE_AT in new:
        if st.get("paused_by") == "battery":  # still paused from an earlier discharge
            return [("push", f"Plug in {name}: battery at {p.percent}%. Its runners are still paused.")]
        return [("pause", f"Plug in {name}: battery at {p.percent}%, it will sleep soon.")]
    if first:
        return [("push", f"Plug in {name}: on battery, {p.percent}%.")]
    return [("push", f"Plug in {name}: battery at {p.percent}%.")]


def planned_pause(log, path: pathlib.Path = DOCKER_STATE) -> str | None:
    """The Docker guard's pause ("plan" or "guard"), or None. The battery guard must not start runners under it."""
    return state_file.load(path, log, read_only=True).get("paused_by")


def check(push, log, name: str, read=read, pause=None, resume=None, state_path: pathlib.Path = STATE,
          dry_run: bool = False, now: float | None = None, docker_state: pathlib.Path = DOCKER_STATE) -> list[str]:
    """One round. `push(title, text)` may raise or return False when it fails. `pause()` drains this laptop's runners
    and returns the names drained; `resume(names)` returns the names started. Returns what it did (or would do).
    Never raises."""
    try:
        return _check(push, log, name, read, pause, resume, state_path, dry_run,
                      time.time() if now is None else now, docker_state)
    except Exception as err:  # noqa: BLE001 - the round goes on without the battery guard
        log(f"battery guard skipped: {type(err).__name__}")
        return []


def _check(push, log, name, read, pause, resume, state_path, dry_run, now, docker_state) -> list[str]:
    p = read()
    st = state_file.load(state_path, log, read_only=dry_run)
    before = copy.deepcopy(st)
    actions = judge(p, st, name)
    st["last"] = None if p is None else {"ac": p.on_ac, "pct": p.percent, "at": int(now)}
    if dry_run:
        return [f"reading: {'no battery or unknown' if p is None else p}"] + [
            f"would {kind}" + (f": {text}" if text else "") for kind, text in actions]
    done, failed, kept = [], False, st
    for kind, text in actions:
        if kind == "pause":
            text += _pause(st, pause, log)
        elif kind == "resume":
            said, loud = _resume(st, resume, log, docker_state)
            # a later retry (after a Docker pause) is quiet, only logged; runners left for Dilshan always say so
            text = (text or f"{name}:") + said if text or loud else ""
            if resume is None:  # nothing was started: the runners are let go only once "start them by hand" is sent
                kept = before
        if text:
            if _sent(push, text, log):
                done.append(f"pushed: {text}")
            else:
                failed = True
    if failed:  # not told: the next round pushes again. What pause and resume did is kept
        st = {**before, "paused_by": kept.get("paused_by"), "runners": kept.get("runners", []), "last": st["last"]}
    state_file.save(state_path, st, log)
    for line in done:
        log(f"BATTERY GUARD {line}")
    return done


def _sent(push, text: str, log) -> bool:
    try:
        ok = push(TITLE, text) is not False
    except Exception as err:  # noqa: BLE001 - ntfy down or no Wi-Fi on battery: tried again next round
        log(f"BATTERY GUARD push failed ({type(err).__name__})")
        return False
    if not ok:
        log("BATTERY GUARD push failed")
    return ok


def _pause(st: dict, pause, log) -> str:
    """Drains the runners; the words the push adds about it."""
    if pause is None:
        return " Pausing needed: the runners are still taking jobs."
    try:
        names = list(pause())
    except Exception as err:  # noqa: BLE001 - said in the push
        log(f"BATTERY GUARD pause failed ({type(err).__name__})")
        names = []
    if not names:
        return " The runners could not be paused: plug it in or stop them by hand."
    st["paused_by"], st["runners"], st["stuck_told"] = "battery", names, []
    log(f"BATTERY GUARD paused {names}")
    return f" Runners {', '.join(names)} go to light mode (fewer jobs at once); running jobs finish."


def _resume(st: dict, resume, log, docker_state: pathlib.Path) -> tuple[str, bool]:
    """Starts the runners this guard paused, unless the Docker guard holds a pause. The words the push adds, and
    whether they must be pushed even with no "back on power" (runners Dilshan has to start, said once per set)."""
    names = st.get("runners") or []
    if resume is None:  # gentle_runner.py was taken away while they were drained
        st["paused_by"], st["runners"] = None, []
        log(f"BATTERY GUARD can't resume {names}: no resume helper, start them by hand")
        return (f" Start runners {', '.join(names)} by hand.", True) if names else ("", False)
    held = planned_pause(log, docker_state)
    if held:
        log(f"BATTERY GUARD left runners paused: the Docker guard holds a pause ({held})")
        return f" Runners {', '.join(names)} stay paused for now (a Docker pause is on).", False
    try:
        started = list(resume(names))
    except Exception as err:  # noqa: BLE001 - tried again next round
        log(f"BATTERY GUARD resume failed ({type(err).__name__})")
        started = []
    left = [n for n in names if n not in started]
    st["runners"] = left
    st["paused_by"] = "battery" if left else None  # the rest are tried again next round
    loud = bool(left) and left != st.get("stuck_told")  # not every retry round: once per set left
    st["stuck_told"] = left
    log(f"BATTERY GUARD resumed {started}" + (f", not {left}" if left else ""))
    return (f" Runners {', '.join(started)} take jobs again." if started else "") + (
        f" Runners {', '.join(left)} could not be started yet." if left else ""), loud


def main() -> None:
    ap = argparse.ArgumentParser(description="Battery guard: shows the reading and what a round would do.")
    ap.add_argument("--name", required=True)
    ap.add_argument("--dry-run", action="store_true", required=True)
    a = ap.parse_args()
    for line in check(lambda t, m: None, print, a.name, dry_run=True):
        print(line)


if __name__ == "__main__":
    main()
