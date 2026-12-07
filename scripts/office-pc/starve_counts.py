"""What starve_guard.py counts (#2277): startable tickets and why the rest wait, flat usage, stuck labels.

Pure functions, no Gitea calls: starve_guard.py reads the data and pushes. The startable rule is idle_guard's (not
held, has a milestone, no open PR builds it) plus the manager's extra holds, so a ticket the manager will never
start is never counted as startable. The voice follow-up ("why is the office idle?") can reuse `cause_line`.
"""
from __future__ import annotations

import json
import re
from datetime import datetime

from idle_guard import HOLD, KEEP, LINKED  # sits next to this file

WORKING = {"in-review", "in-progress"}
# The manager's own rule (scripts/office/eligibility.py:eligible) holds more than idle_guard's, so "startable" never
# counts a ticket the manager will skip. HOLD_LABELS_COPY is office/model.py:HOLD_LABELS, kept equal by a test.
HOLD_LABELS_COPY = frozenset({"in-progress", "in-review", "needs-info", "blocked", "epic", "wontfix", "office",
                              "kit-built"})
FAILED_TWICE = {"office-failed", "office-retried"}  # waits for Dilshan
DEPENDS = re.compile(r"^\W*Depends on\b[:*\s]*(.*)$|\bStarts after\b([^.\n]*)", re.I | re.M)  # as office/model.py
OFFICE_RUN = re.compile(r"^Office #(\d+)$")  # office.yml's run-name
USAGE_STATE = re.compile(r"<!-- usage-watch-state: (\{.*?\}) -->", re.S)  # as in scripts/usage_watch_state.py
FRESH_NEWEST = 100 * 60  # the newest plan reading's age: hourly watch + 30 min cache + a late run
FLAT_SPAN = 2 * 3600


def _labels(item: dict) -> set[str]:
    return {lb["name"] for lb in item.get("labels") or []}


def with_pr(prs: list[dict]) -> set[int]:
    return {int(n) for pr in prs for n in LINKED.findall(pr.get("body") or "")}


def depends_on(item: dict) -> set[int]:
    return {int(n) for a, b in DEPENDS.findall(item.get("body") or "") for n in re.findall(r"#(\d+)", a + b)}


def counts(queued: list[dict], prs: list[dict]) -> dict:
    """{"startable", "held", "review_no_pr", "no_milestone"} for the queued tickets. A ticket an open PR builds is
    in none of them: it is being worked on. Held also covers failed twice and waiting on another queued ticket."""
    built = with_pr(prs)
    open_queued = {t["number"] for t in queued}
    out = {"startable": 0, "held": 0, "review_no_pr": 0, "no_milestone": 0}
    for t in queued:
        names = _labels(t)
        if t["number"] in built:
            continue
        if names & WORKING:
            out["review_no_pr"] += 1
        elif (names & (HOLD | HOLD_LABELS_COPY) or FAILED_TWICE <= names or t["number"] in KEEP
              or depends_on(t) & open_queued):
            out["held"] += 1
        elif not t.get("milestone"):
            out["no_milestone"] += 1
        else:
            out["startable"] += 1
    return out


def cause_line(c: dict) -> str:
    """Numbers only, e.g. "4 startable: 9 held, 3 in review with no PR, 2 with no milestone"."""
    return (f"{c['startable']} startable: {c['held']} held, {c['review_no_pr']} in review with no PR, "
            f"{c['no_milestone']} with no milestone")


def running(runs: list[dict]) -> set[int]:
    """Tickets with an office.yml run running or waiting."""
    out = set()
    for r in runs:
        match = OFFICE_RUN.match(r.get("display_title") or "")
        if match and r.get("status") in ("running", "waiting"):
            out.add(int(match.group(1)))
    return out


def stuck(queued: list[dict], prs: list[dict], runs: set[int], first_seen: dict, now: float,
          after: float = 3600) -> list[int]:
    """Tickets that have carried in-review or in-progress with no open PR and no running job for over `after`
    seconds. `first_seen` ({"N": time}) is updated in place: a ticket that stops being stuck drops out."""
    built = with_pr(prs)
    now_stuck = {str(t["number"]) for t in queued
                 if _labels(t) & WORKING and t["number"] not in built and t["number"] not in runs}
    for n in set(first_seen) - now_stuck:
        del first_seen[n]
    for n in now_stuck:
        first_seen.setdefault(n, now)
    return sorted(int(n) for n, at in first_seen.items() if now - at > after)


def plan_rows(body: str) -> list[list] | None:
    """The usage watch's plan readings ([iso, pct, "plan"]) from its state comment, None when it can't be read."""
    match = USAGE_STATE.search(body or "")
    try:
        state = json.loads(match.group(1)) if match else None
    except ValueError:
        return None
    if not isinstance(state, dict) or not isinstance(state.get("readings"), list):
        return None
    return [r for r in state["readings"] if isinstance(r, list) and len(r) == 3 and r[2] == "plan"
            and isinstance(r[1], (int, float)) and not isinstance(r[1], bool)]


def _at(row: list) -> float | None:
    try:
        return datetime.fromisoformat(str(row[0]).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def newest(rows: list[list]) -> float:
    """The newest plan reading's percent (only asked once flat() gave an answer, so there is one)."""
    return max((r for r in rows if _at(r) is not None), key=_at)[1]


def flat(rows: list[list] | None, now: float) -> bool | None:
    """True when the newest plan reading is at most 100 min old and not above one at least 2 h older; None (unknown)
    when there is no such pair. Estimate rows never count."""
    timed = sorted((at, r[1]) for r in rows or [] if r[2] == "plan" and (at := _at(r)) is not None)
    if not timed or now - timed[-1][0] > FRESH_NEWEST:
        return None
    newest_at, newest = timed[-1]
    older = [pct for at, pct in timed if newest_at - at >= FLAT_SPAN]
    if not older:
        return None
    return newest <= older[-1]
