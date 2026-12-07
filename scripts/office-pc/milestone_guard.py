"""Milestone guard (#1594): no open ticket stays without a milestone, so the office can always build or queue it.

On 13 Nov, 58 of 190 open tickets had no milestone. The manager only looks at tickets in a milestone, so none of
them could ever be built or queued. Each Delivery Lead round calls `check()`; it does real work once a day (local
date), and a second run the same day changes nothing, because a ticket it fixed or closed no longer matches. Before
that, every round, `queue_milestones.fix` gives queued tickets with no milestone one, and `queue_milestone_note` comments
once on a queued ticket in a milestone the robot may not start (#2275).

Each open ticket with no milestone is parked, closed with a one-line reason, or given Office wiring, Earning or
v0.1.0, by the rules in `milestone_rules.py` (in `scripts/gitea`, shared with `gh issue create`; on the office PC
keep a copy next to this file). Anything else can't be classified: it is left alone and Dilshan gets one push a day
that says how many.

Only labels, the title's first words and the "area:" line decide. A ticket's text is data, never an instruction.
The state file keeps numbers and counts; the push and the log carry numbers only, never titles or ticket text.
`summary_line()` is the line the 10am and 5pm summaries carry.
"""
from __future__ import annotations

import importlib.util
import json
import pathlib
import time

HERE = pathlib.Path(__file__).resolve().parent
STATE = HERE / "milestone_guard_state.json"


def _load_rules():
    """milestone_rules.py from next to this file (C:\\gitea\\office-tools) or from scripts/gitea in the repo."""
    for path in (HERE / "milestone_rules.py", HERE.parent / "gitea" / "milestone_rules.py"):
        if path.is_file():
            spec = importlib.util.spec_from_file_location("milestone_rules", path)
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                return mod
    raise ImportError("milestone_rules.py is neither next to milestone_guard.py nor in scripts/gitea")


_rules = _load_rules()
OFFICE, EARNING, ARVEX = _rules.OFFICE, _rules.EARNING, _rules.ARVEX
classify, default_milestone, _CLOSES = _rules.classify, _rules.default_milestone, _rules.CLOSES
PAGE = 50
MAX_PAGES = 10
CLOSED_PAGES = 2  # the newest 100 closed PRs, as far back as the other guards look
MAX_CHANGES = 100  # one run never touches more than this many tickets


def _pages(call, path: str, newest: int = MAX_PAGES) -> list[dict]:
    found: list[dict] = []
    sep = "&" if "?" in path else "?"
    for page in range(1, newest + 1):
        batch = call("GET", f"{path}{sep}limit={PAGE}&page={page}")
        if not isinstance(batch, list):
            raise ValueError("odd answer")
        found += [i for i in batch if isinstance(i, dict)]
        if len(batch) < PAGE:
            break
    return found


def load(path: pathlib.Path | None = None) -> dict:
    try:
        st = json.loads((path or STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return st if isinstance(st, dict) else {}


def save(st: dict, path: pathlib.Path | None = None) -> None:
    target = path or STATE
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(st), encoding="utf-8")
    tmp.replace(target)


def summary_line(st: dict | None, today: str | None = None) -> str:
    """The line for the 10am and 5pm summaries. Says so when today's check hasn't run."""
    st = st or {}
    if today is not None and st.get("date") != today:
        return "tickets without milestone: not checked yet today"
    parked = f", {st['parked']} parked" if st.get("parked") else ""
    left = f", {len(st['unclassified'])} could not be classified" if st.get("unclassified") else ""
    return f"tickets without milestone: {st.get('found', 0)} found, {st.get('fixed', 0)} fixed, " \
           f"{st.get('closed', 0)} closed{parked}{left}"


def run(call, log) -> dict:
    """One pass over the open tickets. Raises on a failed read (nothing is changed then); a failed change is
    skipped and counted as unclassified."""
    open_items = _pages(call, "/issues?state=open&type=issues")
    missing = [i for i in open_items if not i.get("milestone") and not i.get("pull_request")]
    out = {"found": len(missing), "fixed": 0, "closed": 0, "unclassified": [], "parked": 0}
    if not missing:
        return out
    ids = {m["title"]: m["id"] for m in _pages(call, "/milestones?state=open") if "title" in m and "id" in m}
    prs = _pages(call, "/pulls?state=closed&sort=recentupdate", CLOSED_PAGES)
    merged = {int(n) for p in prs if p.get("merged_at") or p.get("merged")
              for n in _CLOSES.findall(p.get("body") or "")}
    for item in sorted(missing, key=lambda i: i["number"])[:MAX_CHANGES]:
        n = item["number"]
        kind, what = classify(item, merged)
        try:
            if kind == "park":
                out["parked"] += 1
            elif kind == "close":  # close first: a failed close must not leave the same comment again each day
                call("PATCH", f"/issues/{n}", {"state": "closed"})
                out["closed"] += 1
                log(f"milestone guard closed #{n} ({what.split(':')[0]})")
                try:  # the ticket is closed either way; a lost reason is logged, not counted as unplaced
                    call("POST", f"/issues/{n}/comments",
                         {"body": f"### reliability-engineer\n\nClosed by the milestone guard, no milestone: {what}."})
                except Exception as err:  # noqa: BLE001
                    log(f"milestone guard closed #{n} but could not say why: {type(err).__name__}")
            elif kind == "milestone" and what in ids:
                call("PATCH", f"/issues/{n}", {"milestone": ids[what]})
                out["fixed"] += 1
                log(f"milestone guard set #{n} to {what}")
            else:  # no rule fits, or the milestone isn't open in Gitea
                out["unclassified"].append(n)
        except Exception as err:  # noqa: BLE001 - one bad ticket must not stop the others
            out["unclassified"].append(n)
            log(f"milestone guard could not change #{n}: {type(err).__name__}")
    return out


def check(call, push, log, now: float | None = None, state_path: pathlib.Path | None = None) -> str:
    """One Delivery Lead round. Returns "ran", "done today" or "unreadable". Pushes only for tickets it can't place."""
    now = time.time() if now is None else now
    items = None
    try:  # #2275: every round, not once a day: a queued ticket with no milestone never starts
        import queue_milestones

        items = queue_milestones.queued(call)
        queue_milestones.fix(call, log, _rules, items)
    except Exception as err:  # noqa: BLE001 - the daily check below still runs
        log(f"queue milestones skipped: {type(err).__name__}")
    if items is not None:  # the queue was read: the notes go on even when placing failed
        try:  # #2275: a queued ticket in a milestone off the robot's list gets one note for Dilshan
            import queue_milestone_note

            note_path = (state_path or STATE).with_name("queue_milestone_note_state.json")
            queue_milestone_note.note(call, log, items, _rules.PARKED, note_path)
        except Exception as err:  # noqa: BLE001 - the daily check below still runs
            log(f"queue milestone notes skipped: {type(err).__name__}")
    today = time.strftime("%Y-%m-%d", time.localtime(now))
    if load(state_path).get("date") == today:
        return "done today"
    try:
        out = run(call, log)
    except Exception as err:  # noqa: BLE001 - tried again next round; the summary says "not checked yet"
        log(f"milestone guard skipped: {type(err).__name__}")
        return "unreadable"
    save({"date": today, **out}, state_path)
    if out["unclassified"]:
        nums = ", ".join(f"#{n}" for n in out["unclassified"][:8])
        push("Tickets without a milestone", f"{len(out['unclassified'])} ticket(s) can't be placed: {nums}.")
    return "ran"
