"""The starve guard's "behind" line (#2289, PR 3): the week's usage more than 10 points behind the pacer line.

usage_pacer_step.py runs earlier in the same Delivery Lead round and keeps this round's reading in
state["usage_pacer"] ({"on", "gap", "reading", "target", "at"}, numbers only). More than BEHIND points behind gives
one line with the gap and one likely cause, the first that matches, from readings the starve guard already has (no
new Gitea call): the office paused, slots full with jobs waiting, too little ready to start, stuck tickets, or else
unknown. starve_guard.py sends it in its one push, at most every REPEAT and never 11pm-7am (its quiet hours). A
missing, off or old pacer reading sends nothing and logs why once, when the reason changes. Pure, no I/O.
"""
from __future__ import annotations

BEHIND = 10.0  # points behind the line: more than this pushes
MAX_AGE = 30 * 60  # the pacer reading must be from this round (a round is 10 minutes)
REPEAT = 6 * 3600
READY_LOW = 5  # starve_guard.LOW: fewer startable tickets than this is "too little ready" (a test keeps them equal)
MAX_LISTED = 10
NOT_A_PAUSE = {"round budget"}  # fresh_rounds cut short: slots aren't idle, but the office isn't paused either


def _num(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def reading(state: dict, now: float) -> tuple[dict | None, str]:
    """This round's pacer reading, or None and why it can't be used."""
    pacer = state.get("usage_pacer")
    if not isinstance(pacer, dict) or not _num(pacer.get("at")):
        return None, "no pacer reading"
    if now - pacer["at"] > MAX_AGE:
        return None, "pacer reading over 30 min old"
    if pacer.get("on") is not True:
        return None, "pacer off"
    if not all(_num(pacer.get(k)) for k in ("gap", "reading", "target")):
        return None, "no pacer reading"
    return pacer, ""


def pause_name(why: str) -> str:
    """A fixed name for fresh_rounds' pause reason, so no setting text reaches the push."""
    if "office-paused" in why:
        return "office-paused"
    if why == "autopilot is off":
        return "autopilot off"
    if why.startswith("quiet hours"):
        return "quiet hours"
    return "paused"


def cause(seen: dict | None, c: dict | None, stuck: list[int] | None) -> str:
    """The likely cause, first match wins. `seen` is this round's fresh_rounds reading (None when old), `c`
    starve_counts.counts (None when the queue was unreadable) and `stuck` starve_counts.stuck (None when unread)."""
    why = str((seen or {}).get("paused") or "")
    if why and why not in NOT_A_PAUSE:
        return f"office paused ({pause_name(why)})"
    if seen and int(seen.get("free", 0)) < 1 and int(seen.get("waiting", 0)) > 0:
        return f"slots full ({int(seen.get('free', 0))} free, {int(seen['waiting'])} jobs waiting)"
    if c is not None and c["startable"] < READY_LOW:
        return f"too little ready to start ({c['startable']} startable)"
    if stuck:
        more = f" +{len(stuck) - MAX_LISTED} more" if len(stuck) > MAX_LISTED else ""
        return f"stuck tickets ({', '.join(f'#{n}' for n in stuck[:MAX_LISTED])}{more})"
    return "cause unknown"


def line(state: dict, now: float, seen: dict | None, c: dict | None, stuck: list[int] | None, said: dict,
         log) -> dict[str, str]:
    """{"behind": push line} when more than BEHIND points behind, else {}. `said` is the starve guard's
    unknown_logged: a reason the reading can't be used is logged once, when it changes."""
    pacer, why = reading(state, now)
    if pacer is None:
        if said.get("behind") != why:
            log(f"starve guard: behind unknown ({why})")
            said["behind"] = why
        return {}
    said.pop("behind", None)
    if not pacer["gap"] < -BEHIND:
        return {}
    return {"behind": f"Usage {pacer['reading']:g}% vs target {pacer['target']:g}% "
                      f"({-pacer['gap']:g} points behind). Likely cause: {cause(seen, c, stuck)}."}
