"""One note on a queued ticket the office may not start (#2275).

The office only builds tickets in a milestone listed in OFFICE_MILESTONES (the one list since #1593: the manager reads
only that one). A queued ticket in another milestone (placed there by `queue_milestones.fix`, or there already, say a
`bug` in v0.1.0) never starts, and until now the only sign was a line in the office PC log. So every Delivery Lead
round, right after the fix, each open, unparked office-queue ticket in a milestone off that list gets one `### office`
comment that names the milestone and says adding it to the list (or moving the ticket to Office wiring, when that one
is on the list) lets it start. Its milestone is never changed: that list is Dilshan's limit.

Never twice: the comment carries MARKER, and a ticket that has it (read from Gitea, so it survives a restart) is not
told again. The numbers already told are kept in a small state file so later rounds don't read their comments again.
At most MAX_NOTES comments and MAX_READS comment reads a round; the rest wait for the next round. An unset, unreadable
or empty list posts nothing and logs one line. A failed read or post is logged and the round carries on. Logs carry
ticket numbers only, never titles.
"""
from __future__ import annotations

import pathlib

import state_file  # sits next to this file
from bug_milestone import MILESTONE, bot_milestones
from queue_milestones import _names

MARKER = "<!-- office:queue-milestone-note -->"
MAX_NOTES = 5
MAX_READS = 10
LIST = "OFFICE_MILESTONES"  # not OFFICE_BOT_QUEUE_MILESTONES: since #1593 that one is only a mirror


def waiting(items: list[dict], allowed: set[str], parked: set[str]) -> list[tuple[int, str]]:
    """(number, milestone) for each queued, unparked ticket in a milestone off the list, oldest first."""
    out = []
    for item in sorted(items, key=lambda i: i["number"]):
        name = (item.get("milestone") or {}).get("title")
        if name and name not in allowed and not _names(item) & parked:
            out.append((item["number"], name))
    return out


def body(name: str, allowed: set[str]) -> str:
    add = f"adding **{name}** to `{LIST}`"
    fix = f"Moving it to **{MILESTONE}** (or {add})" if MILESTONE in allowed else add[0].upper() + add[1:]
    return (f"### office\n\nThis ticket is queued (`office-queue`), but it sits in milestone **{name}**, which isn't in "
            f"`{LIST}`. The office only builds milestones on that list, so it won't start this ticket. {fix} lets "
            f"it start. I won't change either: that's your call.\n\n{MARKER}")


def note(call, log, items: list[dict], parked: set[str], state_path: pathlib.Path) -> list[int]:
    """One pass over this round's queued tickets. The numbers it commented on."""
    allowed, why = bot_milestones(call, LIST)
    if not allowed:
        log(f"queue milestone notes: none posted, {why or LIST + ' is empty'}")
        return []
    found = waiting(items, allowed, parked)
    st = state_file.load(state_path, log)
    told = {n for n in st.get("told") or [] if isinstance(n, int)} & {n for n, _ in found}  # a moved ticket is dropped
    posted, reads = [], 0
    for n, name in found:
        if n in told:
            continue
        if len(posted) >= MAX_NOTES or reads >= MAX_READS:
            log("queue milestone notes: more wait for the next round")
            break
        reads += 1
        try:
            if any(MARKER in (c.get("body") or "") for c in call("GET", f"/issues/{n}/comments") or []):
                told.add(n)  # told before the state file knew (a restart, or a lost save)
                continue
            call("POST", f"/issues/{n}/comments", {"body": body(name, allowed)})
        except Exception as err:  # noqa: BLE001 - one bad ticket must not stop the others; tried again next round
            log(f"queue milestone notes: can't tell #{n}: {type(err).__name__}")
            continue
        told.add(n)
        posted.append(n)
        log(f"queue milestone notes: told #{n} that {name} isn't on {LIST}")
    if told != set(st.get("told") or []):
        state_file.save(state_path, {"told": sorted(told)}, log)
    return posted
