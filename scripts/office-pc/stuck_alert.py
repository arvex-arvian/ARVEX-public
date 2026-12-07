"""Stuck alert (#2353): when the office stalls, say why with numbers; when buildable work runs low, say so first.

On 3 Dec nothing merged from 3:29am. The stuck pushes came, but the cause push only knew one cause and said "Looking for
the cause" for hours, while the real one was plain from counts: no ticket ready to build and 6 sent-back PRs parked
waiting on Dilshan, so the slots ran helper jobs only. Run by the Delivery Lead each round, as an alarm. Two pushes:
- cause: nothing merged for STUCK_AFTER + CAUSE_AFTER (15 minutes after the office alarm's "stuck") while PRs are
  open. Once per stall, with the counts: PRs sent back, parked "waiting on Dilshan", approved, tickets ready to build;
- queue low: fewer than QUEUE_LOW tickets a developer can start while a runner slot has been free (fresh_rounds.py's
  reading) for SLOT_FREE_AFTER. Once per episode; it gives the parked count and asks the product manager for tickets.
Each goes out at any hour, and once more after 7am if it came at night and is still open; one that cleared overnight
is not repeated. "Turn off office alerts" (ARVEX's office_alerts.json) silences both; "urgent only" the queue low.
The last merge is the merge audit's `audited_until`, unknown when the audit hasn't run lately (stall_rules.last_merge).
Anything unreadable is unknown, never 0. State:
stuck_alert_state.json (state_file). Numbers only go into the push. No Claude.
"""
from __future__ import annotations

import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import stall_rules as sr  # noqa: E402 - sits next to this file
import starve_counts as sc  # noqa: E402
import state_file  # noqa: E402
from digest_problems import FRESH_MAX_AGE, PARKED  # noqa: E402

STATE = HERE / "stuck_alert_state.json"
SENT_BACK = "changes-requested"
APPROVED = "ready-to-merge"


def slot_clock(st: dict, state: dict, now: float) -> None:
    """Start, keep or stop the "a slot is free" clock (`free_since`) from this round's fresh_rounds reading. A missing
    or old reading, or a round cut short by its budget, is unknown: the clock neither starts nor stops."""
    seen = (state.get("fresh_rounds") or {}).get("now") or {}
    if not seen or now - seen.get("at", 0) > FRESH_MAX_AGE or seen.get("paused") == "round budget":
        return
    if seen.get("paused") or seen.get("waiting", 0) or seen.get("started") or int(seen.get("free", 0)) <= 0:
        st.pop("free_since", None)  # paused on purpose, jobs waiting or just started, or every slot busy
    else:
        st.setdefault("free_since", now)


def ready_count(call, prs: list[dict]) -> int:
    """Tickets a developer can start: the starve guard's rule (starve_counts.counts)."""
    queued = []
    for page in range(1, 9):
        batch = call("GET", f"/issues?state=open&type=issues&labels=office-queue&limit=50&page={page}")
        queued += batch
        if len(batch) < 50:
            break
    return sc.counts(queued, prs)["startable"]


def pr_counts(prs: list[dict]) -> tuple[int, int, int]:
    """(sent back, sent back and parked waiting on Dilshan, approved) among the open PRs."""
    names = [{lb["name"] for lb in p.get("labels") or []} for p in prs]
    back = [n for n in names if SENT_BACK in n]
    return len(back), sum(1 for n in back if n & PARKED), sum(1 for n in names if APPROVED in n)


def _n(count: int | None, word: str) -> str:
    return f"unknown {word}s" if count is None else f"{count} {word}{'' if count == 1 else 's'}"


def cause_text(minutes: int, open_prs: int, back: int, parked: int, approved: int, ready: int | None) -> str:
    text = (f"Nothing merged for {minutes} minutes with {_n(open_prs, 'PR')} open. Counts: {_n(back, 'PR')} sent back, "
            f"{parked} of them parked waiting on you; {approved} approved; {_n(ready, 'ticket')} ready to build.")
    if ready is not None and ready < sr.QUEUE_LOW and back and parked == back:
        return text + " Likely cause: no buildable work. The queue is empty and every sent-back PR waits on you."
    if ready is not None and ready < sr.QUEUE_LOW:
        return text + " Likely cause: too few tickets ready to build."
    if approved:
        return text + " Likely cause: approved PRs are not merging. Check the merge helper."
    return text


def alerts(call, log, state: dict, st: dict, prs: list[dict], now: float) -> tuple[dict, set]:
    """({key: (title, message, urgent)} for each alert that is on now, {kinds that can't be told this round}). The
    cause's key carries the last merge's time, so a new stall is told even when no round saw the old one end."""
    out, unknown = {}, set()
    slot_clock(st, state, now)
    merged = sr.last_merge(state, now)
    if merged is None:
        unknown.add("cause")
    stalled = bool(prs) and merged is not None and now - merged >= sr.STUCK_AFTER + sr.CAUSE_AFTER
    free_for = now - st["free_since"] if isinstance(st.get("free_since"), (int, float)) else 0
    starving = free_for >= sr.SLOT_FREE_AFTER
    if not (stalled or starving):
        return out, unknown
    back, parked, approved = pr_counts(prs)
    try:
        ready = ready_count(call, prs)
    except Exception as err:  # noqa: BLE001 - unknown, never 0
        ready = None
        log(f"stuck alert: queue unreadable ({type(err).__name__})")
    if stalled:
        msg = cause_text(int((now - merged) // 60), len(prs), back, parked, approved, ready)
        out[f"cause:{int(merged)}"] = ("ARVEX office: why nothing merges", msg, True)
    if starving and ready is None:
        unknown.add("queue_low")
    elif starving and ready < sr.QUEUE_LOW:
        out["queue_low"] = ("ARVEX office: queue low on buildable work",
                            f"Only {_n(ready, 'ticket')} a developer can start, and a runner slot has been free for "
                            f"{int(free_for // 60)} minutes. {_n(parked, 'sent-back PR')} parked waiting on you. "
                            "Product manager: please file real tickets ready to build.", False)
    return out, unknown


def check(call, push, log, state: dict, prs: list[dict], now: float | None = None, path: pathlib.Path | None = None,
          mode: str | None = None) -> list[str]:
    """One round. Returns the alerts it pushed. `state` is the Delivery Lead's round state (read only here)."""
    now = time.time() if now is None else now
    path = path or STATE
    st = state_file.load(path, log, push)
    if not isinstance(st.get("told"), dict):
        st["told"] = {}
    told, sent = st["told"], []
    try:
        out, unknown = alerts(call, log, state, st, prs, now)
        for key in [k for k in told if k not in out and k.split(":")[0] not in unknown]:
            del told[key]  # over: the next stall or episode is told again, and nothing is repeated at 7am
        mode = sr.alerts_mode() if mode is None else mode
        for key, (title, msg, urgent) in out.items():
            if not sr.due(told, key, now):
                continue
            if sr.silenced(mode, urgent):
                log(f"stuck alert: {key} not pushed, office alerts are {mode}")
            elif push(title, msg) is False:
                continue  # tried again next round
            else:
                sent.append(key.split(":")[0])
                log(f"stuck alert: pushed {sent[-1]}: {msg}")
            sr.mark(told, key, now)
        return sent
    finally:
        state_file.save(path, st, log)
