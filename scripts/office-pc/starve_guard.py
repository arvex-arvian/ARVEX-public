"""Starve guard (#2277): one push when the office has too little to start, or sits idle while usage stays flat.

On 30 Nov the office sat nearly idle from 5pm to 9:30pm (usage 3% to 4%) and nothing told Dilshan: idle_guard.py only
fires when no build job has run for 30 minutes, and a trickle of reviews kept it quiet. Each Delivery Lead round,
right after the idle guard, this checks four things and sends one push with a line for each that is due:
- low: fewer than 5 queued tickets can start (idle_guard's rule: not held, has a milestone, no open PR builds it),
  two rounds in a row, so a top-up mid-round doesn't flap;
- flat: the usage watch's weekly plan figure has not risen in 2 hours while a build slot is free, no job waits and
  the office is not paused (fresh_rounds.py's reading this round). Not while idle_guard pushed in the last 3 hours:
  it already said the office is idle;
- stuck: tickets carrying in-review or in-progress for over an hour with no open PR and no running office job;
- behind: usage more than 10 points behind the pacer line, with one likely cause (starve_behind.py, every 6 h).
Each line says the likely cause from counts. Each check repeats at most every 3 hours, and nothing goes out from 11pm
to 7am (PC clock, like the digest): the first round after 7am checks again, so a push only goes out if it is still so.
Anything unreadable is unknown, never 0: that check is skipped with one log line when its reason changes.

State is in starve_guard_state.json (state_file: a corrupt file starts from its .bak). Only numbers and times go into
it and into the push. No Claude.
"""
from __future__ import annotations

import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import starve_behind as sb  # noqa: E402 - sits next to this file
import starve_counts as sc  # noqa: E402
import state_file  # noqa: E402
from digest_problems import FRESH_MAX_AGE, GITEA_BOTS  # noqa: E402

STATE = HERE / "starve_guard_state.json"
LOW = 5
LOW_ROUNDS = 2
REPEAT = 3 * 3600
IDLE_TOLD = 3 * 3600  # idle_guard pushed this recently: (b) stays quiet
READ_EVERY = 30 * 60  # the usage comment changes hourly, and the Office ops issue has many comment pages
SINCE = 3 * 3600  # comments edited since then: the hourly usage comment is always among them
MARKER = "<!-- usage-watch -->"
MAX_LISTED = 10
TITLE = "ARVEX office is starving"


def pages(call, path: str, most: int, key: str | None = None) -> list[dict]:
    out = []
    for page in range(1, most + 1):
        batch = call("GET", f"{path}{'&' if '?' in path else '?'}limit=50&page={page}")
        batch = (batch.get(key) or []) if key else batch
        out += batch
        if len(batch) < 50:
            break
    return out


def _ours(c: dict) -> bool:
    return (c.get("user") or {}).get("login") in GITEA_BOTS and (c.get("body") or "").startswith(MARKER)


def usage_rows(call, use: dict, now: float) -> list[list] | None:
    """The plan readings from the usage watch's comment. Its id is kept in `use`, so later reads are one call."""
    if use.get("comment_id"):
        try:
            c = call("GET", f"/issues/comments/{int(use['comment_id'])}")
            if _ours(c):
                return sc.plan_rows(c["body"])
        except Exception:  # noqa: BLE001 - deleted or unreadable: look it up again below
            pass
    ops = call("GET", "/issues?state=open&type=issues&labels=office-ops&limit=1")
    if not ops:
        return None
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - SINCE))  # edited hourly: a short list, one call
    mine = [c for c in call("GET", f"/issues/{ops[0]['number']}/comments?since={since}") if _ours(c)]
    if not mine:
        return None
    use["comment_id"] = int(mine[-1]["id"])
    return sc.plan_rows(mine[-1]["body"])


def fresh(state: dict, now: float) -> dict | None:
    """This round's fresh_rounds reading (slots, waiting jobs, paused), None when it is missing or old."""
    seen = (state.get("fresh_rounds") or {}).get("now") or {}
    return seen if seen and now - seen.get("at", 0) <= FRESH_MAX_AGE else None


def idle_slots(state: dict, now: float) -> int | None:
    """Free slots when the office is idle (a slot free, no job waiting, not paused), 0 when it isn't, None when this
    round's fresh_rounds reading is missing or old."""
    if (seen := fresh(state, now)) is None:
        return None
    if seen.get("paused") or seen.get("waiting", 0) != 0 or seen.get("started"):
        return 0
    return max(int(seen.get("free", 0)), 0)


def unknown(st: dict, key: str, why: str, log) -> None:
    said = st.setdefault("unknown_logged", {})
    if said.get(key) != why:
        log(f"starve guard: {key} unknown ({why})")
        said[key] = why


def stuck_line(call, log, st: dict, queued: list[dict], prs: list[dict], now: float, out: dict) -> list[int] | None:
    try:
        runs = sc.running(pages(call, "/actions/tasks", 2, "workflow_runs"))
    except Exception as err:  # noqa: BLE001
        unknown(st, "stuck", f"jobs unreadable: {type(err).__name__}", log)
        return
    st.get("unknown_logged", {}).pop("stuck", None)
    found = sc.stuck(queued, prs, runs, st.setdefault("first_seen", {}), now)
    if found:
        listed = ", ".join(f"#{n}" for n in found[:MAX_LISTED])
        more = f" +{len(found) - MAX_LISTED} more" if len(found) > MAX_LISTED else ""
        out["stuck"] = f"In review or in progress over 1 h with no PR and no job: {listed}{more}."
    return found


def lines(call, log, state: dict, st: dict, now: float) -> dict[str, str]:
    """{check: push line} for every check whose problem is there now."""
    out, stuck = {}, None
    try:
        queued = pages(call, "/issues?state=open&type=issues&labels=office-queue", 8)
        prs = pages(call, "/pulls?state=open", 4)
        c = sc.counts(queued, prs)
    except Exception as err:  # noqa: BLE001 - unknown, never 0
        queued = c = None
        st["low_rounds"] = 0  # "2 rounds in a row" means 2 readable rounds with nothing unknown between them
        unknown(st, "low", f"queue unreadable: {type(err).__name__}", log)
        unknown(st, "stuck", f"queue unreadable: {type(err).__name__}", log)
    if c is not None:
        st["ready"] = {"n": c["startable"], "at": now}  # the daily summary's "tickets ready" (#1594)
        st.get("unknown_logged", {}).pop("low", None)
        st["low_rounds"] = st.get("low_rounds", 0) + 1 if c["startable"] < LOW else 0
        if st["low_rounds"] >= LOW_ROUNDS:
            out["low"] = f"Few tickets can start. {sc.cause_line(c)}."
        if (seen := fresh(state, now)) and seen.get("waiting", 0) != 0:
            st["first_seen"] = {}  # a run waiting for a runner has no task yet: the hour starts once nothing waits
            unknown(st, "stuck", "jobs waiting for a runner", log)
        else:
            stuck = stuck_line(call, log, st, queued, prs, now, out)
    use = st.get("usage") if isinstance(st.get("usage"), dict) else {}
    if now - use.get("read_at", 0) >= READ_EVERY:
        use = {"read_at": now, "comment_id": use.get("comment_id")}
        try:
            use["rows"] = usage_rows(call, use, now)
        except Exception as err:  # noqa: BLE001 - unknown until the next read
            use["rows"], use["error"] = None, type(err).__name__
        st["usage"] = use
    is_flat, free = sc.flat(use.get("rows"), now), idle_slots(state, now)
    if is_flat is None or free is None:
        why = (f"usage read failed: {use['error']}" if use.get("error") else "no fresh plan readings 2 h apart"
               ) if is_flat is None else "no slot reading"
        unknown(st, "flat", why, log)
    else:
        st.get("unknown_logged", {}).pop("flat", None)
        told_idle = now - (state.get("idle_guard") or {}).get("pushed", 0) < IDLE_TOLD
        if is_flat and free and not told_idle:
            cause = f" {sc.cause_line(c)}." if c is not None else ""
            out["flat"] = f"Usage flat at {sc.newest(use['rows']):g}% for 2 h, {free} slots idle.{cause}"
    out.update(sb.line(state, now, fresh(state, now), c, stuck, st.setdefault("unknown_logged", {}), log))
    return out


def check(call, log, state: dict, push, now: float | None = None, path: pathlib.Path | None = None) -> list[str]:
    """One round. Returns the checks it pushed. `state` is the Delivery Lead's round state (read only here)."""
    now = time.time() if now is None else now
    path = path or STATE
    st = state_file.load(path, log, push)
    for key in ("told", "first_seen", "unknown_logged", "usage"):  # a hand-edited or old file never stops the guard
        if not isinstance(st.get(key), dict):
            st.pop(key, None)
    for key in ("told", "first_seen"):  # times only
        st[key] = {k: v for k, v in st.get(key, {}).items()
                   if isinstance(v, (int, float)) and not isinstance(v, bool)}
    use = st.get("usage", {})
    if not isinstance(use.get("read_at", 0), (int, float)) or not isinstance(use.get("rows") or [], list):
        st.pop("usage", None)
    if not isinstance(st.get("low_rounds"), int):
        st["low_rounds"] = 0
    try:
        found = lines(call, log, state, st, now)
        hour = time.localtime(now).tm_hour
        if hour >= 23 or hour < 7:  # quiet: `told` is left alone, so 7am pushes if it is still so
            return []
        told = st.setdefault("told", {})
        due = [k for k in ("low", "flat", "stuck", "behind") if k in found
               and now - told.get(k, 0) >= (sb.REPEAT if k == "behind" else REPEAT)]
        if not due or push(TITLE, " ".join(found[k] for k in due)) is False:
            return []
        for k in due:
            told[k] = now
        log(f"starve guard: pushed {', '.join(due)}")
        return due
    finally:
        state_file.save(path, st, log)
