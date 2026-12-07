"""Every queued ticket gets a milestone, checked each round (#2275).

The manager only looks at tickets in a milestone. On 30 Nov #2263-#2265 were queued with no milestone, nothing could
start, and the office sat nearly idle from 5pm to 9:30pm: the milestone guard only places tickets once a day. So every
Delivery Lead round (from milestone_guard.check, before its once-a-day part) gives each open, unparked office-queue
ticket with no milestone the one `milestone_rules` picks (`queue_milestone`: Office wiring when the rules pick none).

A ticket that already has a milestone is never moved: OFFICE_BOT_QUEUE_MILESTONES is Dilshan's limit on where the
robot's label may start work, so moving a ticket into a listed milestone would work around it. When the rules' choice
isn't on that list, the ticket is placed there anyway (as the daily guard would) and the log says the robot's label
doesn't count there, so Dilshan decides (`queue_milestone_note` tells him once on the ticket). Parked tickets and
notes are left to the daily guard.

A failed read or change is logged and the round carries on. Logs carry ticket numbers only, never titles.
"""
from __future__ import annotations

from bug_milestone import bot_milestones, milestone_ids

QUEUE_LABEL = "office-queue"
PAGE = 50
MAX_PAGES = 10
MAX_MOVES = 20  # one round never places more than this many; the next round goes on
SHOWN = 5  # ticket numbers named in one "missing milestone" line


def _names(item: dict) -> set[str]:
    return {lb.get("name") for lb in item.get("labels") or [] if isinstance(lb, dict)}


def queued(call) -> list[dict]:
    """The open office-queue issues. The label is checked here too: Gitea drops an unknown label filter."""
    found: list[dict] = []
    for page in range(1, MAX_PAGES + 1):
        batch = call("GET", f"/issues?state=open&type=issues&labels={QUEUE_LABEL}&limit={PAGE}&page={page}")
        if not isinstance(batch, list):
            raise ValueError("odd answer")
        found += [i for i in batch if isinstance(i, dict) and not i.get("pull_request") and QUEUE_LABEL in _names(i)]
        if len(batch) < PAGE:
            break
    return found


def targets(items: list[dict], rules) -> list[tuple[int, str]]:
    """(number, milestone) for each queued ticket with no milestone that the rules place, oldest first."""
    out = []
    for item in sorted(items, key=lambda i: i["number"]):
        if item.get("milestone"):
            continue  # never moved: see the module note
        kind, name = rules.classify(item)
        if kind in ("milestone", "unclassified"):  # "park" and "close" are the daily guard's
            out.append((item["number"], rules.queue_milestone(_names(item), name or None)))
    return out


def fix(call, log, rules, items: list[dict] | None = None) -> list[int]:
    """One pass over `items` (read here when None), which then show the milestones it set. The numbers it gave a
    milestone. Raises only when the queued tickets or milestones can't be read."""
    items = queued(call) if items is None else items
    found = targets(items, rules)
    if not found:
        return []
    ids = milestone_ids(call)
    allowed, why = bot_milestones(call)
    if allowed is None:
        log(f"queue milestones: can't tell where the robot's label counts: {why}")
    missing: dict[str, list[int]] = {}
    for n, name in found:
        if name not in ids:  # dropped before the cap, so they can't take the round's slots every time
            missing.setdefault(name, []).append(n)
    for name, ns in missing.items():  # one line per milestone, so a long wait doesn't flood the log every round
        more = f" and {len(ns) - SHOWN} more" if len(ns) > SHOWN else ""
        shown = ", ".join(f"#{n}" for n in ns[:SHOWN])
        log(f"queue milestones: can't place {shown}{more}: milestone {name!r} is missing on Gitea")
    found = [(n, name) for n, name in found if name in ids]
    placed = []
    for n, name in found[:MAX_MOVES]:
        try:
            call("PATCH", f"/issues/{n}", {"milestone": ids[name]})
        except Exception as err:  # noqa: BLE001 - one bad ticket must not stop the others
            log(f"queue milestones: can't place #{n}: {type(err).__name__}")
            continue
        placed.append(n)
        next(i for i in items if i["number"] == n)["milestone"] = {"title": name}  # queue_milestone_note reads it
        note = "" if allowed is None or name in allowed else "; the robot's label doesn't count there, Dilshan decides"
        log(f"queue milestones: set #{n} to {name}{note}")
    if len(found) > MAX_MOVES:
        log(f"queue milestones: {len(found) - MAX_MOVES} more wait for the next round")
    return placed
