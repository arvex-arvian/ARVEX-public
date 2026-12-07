"""The heartbeat's merge watch (#2353): PRIVATE says so when nothing merges, not only when DILSHAN's guard stops.

On the night of 3 Dec DILSHAN's Delivery Lead ran every round, so `heartbeat.py watch` on PRIVATE stayed quiet, while
nothing merged from 3:29am. Now the beat also carries the last merge (the merge audit's `audited_until`), the open
PR count and the office alerts switch, and the watch pushes once per stall when the last merge is older than
STUCK_AFTER while PRs are open. A new merge ends the stall. A push from the night is said once more after 7am if the
stall is still on. "Turn off office alerts" on DILSHAN (carried in the beat) silences it. A beat with no merge time
(an older Delivery Lead) or that can't be read says nothing here: heartbeat.judge already covers an unreadable one.
Copy this file and `stall_rules.py` next to `heartbeat.py` on both laptops; without them the beat and the watch go
on as before and the watch logs "merge watch skipped".
"""
from __future__ import annotations

import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import stall_rules as sr  # noqa: E402 - sits next to this file

KEYS = ("merged", "open", "alerts")


def facts(path: pathlib.Path, state: dict | None, prs: list[dict] | None, now: float) -> dict:
    """The beat's extra fields. With the round's state and PRs (the beat at a round's end): the last merge's time
    (left out when the merge audit hasn't run lately: stall_rules.last_merge), the open PRs and the alerts switch.
    Without (the beat at a round's start): the last beat's, carried over."""
    if state is None or prs is None:
        try:
            old = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {k: old[k] for k in KEYS if k in old} if isinstance(old, dict) else {}
    out = {"open": len(prs), "alerts": sr.alerts_mode()}
    merged = sr.last_merge(state, now)
    if merged is not None:
        out["merged"] = int(merged)
    return out


def check(text: str | None, state: dict, now: float, name: str, push, note, late: float) -> bool:
    """One watch run over the fetched beat. `state` is the watch's state ("merges" is kept in it); `push(title, msg)`
    returns True when it went out. True when this run pushed. A beat older than `late` is the "guard silent" push's
    business: its merge facts are old too, so nothing is judged from them."""
    try:
        data = json.loads(text) if text else None
    except ValueError:
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("epoch"), (int, float)) or now - data["epoch"] > late:
        return False  # unreachable, unreadable or stale: unknown, so the told stall is kept
    merged, open_prs = data.get("merged"), data.get("open")
    if (not isinstance(merged, (int, float)) or isinstance(merged, bool) or not isinstance(open_prs, int)
            or isinstance(open_prs, bool)):
        return False  # no merge time in the beat: nothing to judge
    if not isinstance(state.get("merges"), dict):
        state["merges"] = {}
    told, key = state["merges"], f"merged:{int(merged)}"
    stalled = open_prs > 0 and now - merged >= sr.STUCK_AFTER
    for k in list(told):
        if k != key or not stalled:
            del told[k]  # a merge since, or no PR open: that stall is over
    if not stalled or not sr.due(told, key, now):
        return False
    mode = data.get("alerts") if data.get("alerts") in sr.MODES else "all"
    if sr.silenced(mode, urgent=True):
        note(f"merge watch: not pushed, office alerts are {mode}")
        sr.mark(told, key, now)
        return False
    title = f"ARVEX: nothing merged on {name}"
    msg = (f"Nothing has merged for {int((now - merged) // 60)} minutes while {open_prs} PR"
           f"{'' if open_prs == 1 else 's'} are open. {name}'s Delivery Lead still runs, so the office itself has "
           "stalled. Its stuck alert names the cause.")
    if not push(title, msg):
        return False  # tried again on the next run
    sr.mark(told, key, now)
    note(f"pushed: {title}")
    return True
