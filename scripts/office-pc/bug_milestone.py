"""Which milestone the bug watcher files into, and whether its office-queue label will count there (#1967).

The office manager ignores an office-queue label put on by the robot unless the ticket's milestone is listed in
OFFICE_BOT_QUEUE_MILESTONES. A watcher ticket without one looked queued but could never start (#1517, #1966), so the
watcher files into MILESTONE and only adds office-queue when the robot may queue there. Used by auto_bug_tickets.py,
and by burn_guard.py, queue_empty.py and queue_milestones.py (#2275), so every office filer places a ticket the same way.
"""
from __future__ import annotations

from bug_state import Call

MILESTONE = "Office wiring"


def milestone_ids(call: Call) -> dict[str, int]:
    """Every open milestone's id by title."""
    pages = (call("GET", f"/milestones?state=open&limit=50&page={pg}") for pg in (1, 2, 3))  # like the labels
    return {m["title"]: m["id"] for page in pages for m in page}


def bot_milestones(call: Call, name: str = "OFFICE_BOT_QUEUE_MILESTONES") -> tuple[set[str] | None, str]:
    """(the milestones in the variable `name`, or None with why it can't be told)."""
    try:
        listed = (call("GET", f"/actions/variables/{name}") or {}).get("data") or ""
    except Exception as exc:  # 404: the variable isn't set. Anything else: can't tell, so don't queue
        why = "isn't set" if getattr(exc, "status", None) == 404 else f"can't be read ({type(exc).__name__})"
        return None, f"{name} {why}"
    return {m.strip() for m in listed.split(",") if m.strip()}, ""


def queue_milestone(call: Call) -> tuple[int | None, bool, str]:
    """(MILESTONE's id or None, may the robot queue there, why not). Read on every run, like the labels."""
    ids = milestone_ids(call)
    if MILESTONE not in ids:
        return None, False, f"milestone {MILESTONE!r} is missing on Gitea"
    listed, why = bot_milestones(call)
    if listed is None:
        return ids[MILESTONE], False, why
    if MILESTONE not in listed:
        return ids[MILESTONE], False, f"milestone {MILESTONE!r} isn't in OFFICE_BOT_QUEUE_MILESTONES"
    return ids[MILESTONE], True, ""


def milestone_field(call: Call, log, who: str) -> dict:
    """{"milestone": id} for a new office ticket (#2275), or {} with one log line: a ticket is never held back by it."""
    try:
        milestone = queue_milestone(call)[0]
    except Exception as exc:  # noqa: BLE001 - the ticket matters more than its milestone; the round fixes it later
        log(f"{who}: no milestone for the new ticket, milestones can't be read ({type(exc).__name__})")
        return {}
    if milestone is None:
        log(f"{who}: no milestone for the new ticket, milestone {MILESTONE!r} is missing on Gitea")
        return {}
    return {"milestone": milestone}
