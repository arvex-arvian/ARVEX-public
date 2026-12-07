"""Office status: the spoken status, merged, waiting and asks lines (split from office_status.py, #1747)."""

from __future__ import annotations

from typing import Any

from ..autopilot.oks import BY_HAND, OkItem, item_line
from ..watch.github import count_word
from ._office_status_text import _cap, _items, _labels, _things, _total, building_names, clean_title, stage_of


def status_line(issues: list[dict], red: int, titles: bool = False, waiting: int = 0) -> str:
    """ "Three in progress, two in review, one blocked. Checks are green." from open issues and red PRs.
    With `titles`, the tickets in progress are named: "Building the owner lock. Two in review. ..."
    With `waiting` runs (#1153): "Two building, three waiting for a runner. ..." (no names: we can't tell which)."""
    counts = {"In progress": 0, "In review": 0, "Blocked": 0}
    building: list[dict] = []
    for issue in issues:
        stage = stage_of(_labels(issue))
        if stage in counts:
            counts[stage] += 1
        if stage == "In progress":
            building.append(issue)
    waiting = min(waiting, counts["In progress"])  # an in-progress ticket whose run no runner has taken
    counts["In progress"] -= waiting
    parts = [f"{count_word(n)} {stage.lower()}" for stage, n in counts.items() if n]
    names = building_names(building) if titles and not waiting else ""
    if waiting:
        head = [f"{count_word(counts['In progress'])} building"] if counts["In progress"] else []
        head.append(f"{count_word(waiting)} waiting for a runner")
        rest = [f"{count_word(n)} {stage.lower()}" for stage, n in counts.items() if n and stage != "In progress"]
        first = _cap(", ".join(head + rest)) + "."
    elif names:
        rest = [f"{count_word(n)} {stage.lower()}" for stage, n in counts.items() if n and stage != "In progress"]
        first = f"Building {names}." + (f" {_cap(', '.join(rest))}." if rest else "")
    else:
        first = _cap(", ".join(parts)) + "." if parts else "All quiet. Nothing in progress."
    if red == 0:
        checks = "Checks are green." if parts or waiting else ""
    elif red == 1:
        checks = "One PR has red checks."
    else:
        checks = f"{_cap(count_word(red))} PRs have red checks."
    return f"{first} {checks}".strip()


def merged_line(found: Any, numbers: bool) -> str:
    items = _items(found)
    total = _total(found, items)
    if total == 0:
        return "Nothing's been merged yet today."
    what = "One thing" if total == 1 else f"{_cap(count_word(total))} things"
    names = _things(items, total, numbers, "PR")
    return f"{what}: {names}." if names else f"{what} merged today."


def waiting_line(found: Any, numbers: bool) -> str:
    items = _items(found)
    total = _total(found, items)
    if total == 0:
        return "Nothing's waiting on you."
    what = "one ticket needs you" if total == 1 else f"{count_word(total)} tickets need you"
    names = _things(items, total, numbers, "ticket")
    return f"Yes, {what}: {names}." if names else f"Yes, {what}."


MAX_ASKS = 5  # asks read out; the rest are "And two more." (#1060)
NOTHING_NEEDS_YOU = "Nothing needs you right now."
OK_POINTER = "Say what's waiting for my OK to go through them."


def _ok_line(item: OkItem) -> str:
    if item.kind in BY_HAND:
        return _cap(item_line(item)) + "."  # "Payout sign-up, which you do by hand."
    return f"{_cap(item_line(item))}, waiting for your OK."


def _ticket_line(issue: dict) -> str:
    title = clean_title(issue.get("title"))
    number = issue.get("number")
    head = f"Ticket {number} needs your answer" if isinstance(number, int) else "A ticket needs your answer"
    return f"{head}: {title}." if title else f"{head}."


def asks_line(oks: list[OkItem] | None, tickets: list[dict] | None) -> str:
    """ "What do you need from me?" (conversation-designer, #1060): a count, then one line per ask, OK items in
    the queue's order, then by-hand items, then tickets, at most MAX_ASKS. None is a part that couldn't be read:
    it is said, and "nothing needs you" is only said when both parts were read."""
    if oks is None and tickets is None:
        return "I couldn't check the office right now."
    items = sorted(oks or [], key=lambda i: i.kind in BY_HAND)  # stable: the queue's order within each group
    asks = [_ok_line(i) for i in items] + [_ticket_line(t) for t in tickets or []]
    parts: list[str] = []
    if asks:
        n = len(asks)
        parts.append("One thing needs you." if n == 1 else f"{_cap(count_word(n))} things need you.")
        parts += asks[:MAX_ASKS]
        if n > MAX_ASKS:
            parts.append(f"And {count_word(n - MAX_ASKS)} more.")
        if items:
            parts.append(OK_POINTER)
    if tickets is None:
        parts.append("I couldn't check the office." if items else
                     "Nothing is waiting for your OK, but I couldn't check the office.")
    elif oks is None:
        parts.append("I couldn't check the OK list." if tickets else
                     "No tickets need your answer, but I couldn't check the OK list.")
    return " ".join(parts) or NOTHING_NEEDS_YOU
