"""The daily summary's guards line (#1594): which red guards a ticket covers, row by row.

guards.json's `tickets` lists every open red ticket but not which row each one is for, and red_tickets.py files
tickets only for some rows, at most 3 a round and 5 a day. So a red row counts as covered only when red_tickets.py
has a cause for it this round and every one of those causes holds an open ticket the office may build. A ticket
that closed while its red stayed (`told_closed`), a NO_QUEUE cause, or one past QUEUE_COMEBACKS (filed without
office-queue) waits for Dilshan. Any other red row needs Dilshan. Only guard names and ticket numbers go out.
"""
from __future__ import annotations

import re

import red_tickets  # sits next to this file

NAME = re.compile(r"[\w ():.-]{1,40}")  # a guard row's name: fixed words from guard_status.py, nothing else
DISK = "Disk space (C:)"
FILED = {"digest:disk": DISK, "runner:": "Runner guard", "digest:": "Still-stuck digest",
         "claude_app": "Claude app guard (DILSHAN)"}  # red_tickets cause key prefix -> its row; first match wins


def row_of(key: str) -> str | None:
    return next((row for prefix, row in FILED.items() if key.startswith(prefix)), None)


def _ticket(key: str, entry) -> int | None:
    """The open ticket the office may build for `key`, or None."""
    if key in red_tickets.NO_QUEUE or not isinstance(entry, dict) or "cleared" in entry or entry.get("told_closed"):
        return None
    comebacks = entry.get("comebacks", 0)
    if not isinstance(comebacks, int) or comebacks >= red_tickets.QUEUE_COMEBACKS:
        return None
    n = entry.get("number")
    return n if isinstance(n, int) and not isinstance(n, bool) and n > 0 else None


def covered(red: list, lead: dict | None, now: float) -> tuple[set[str], list[int]]:
    """The red row names a ticket covers, and those tickets' numbers."""
    lead = lead if isinstance(lead, dict) else {}
    filed = lead.get("red_tickets") if isinstance(lead.get("red_tickets"), dict) else {}
    keys: dict[str, list[str]] = {}
    for key in red_tickets.causes(lead, now, disk=DISK in red):
        keys.setdefault(row_of(key), []).append(key)
    rows, numbers = set(), set()
    for row in red:
        tickets = [_ticket(k, filed.get(k)) for k in keys.get(row, [])]
        if tickets and None not in tickets:
            rows.add(row)
            numbers.update(tickets)
    return rows, sorted(numbers)


def guards_line(page: dict | None, lead: dict | None, now: float) -> tuple[str, str]:
    """(state, text) from a guards.json the caller found fresh, and the Delivery Lead's state for red_tickets."""
    rows = (page or {}).get("rows")
    if not isinstance(rows, list):
        return "unknown", "Guards: unknown."
    red = [r.get("name") for r in rows if isinstance(r, dict) and r.get("state") == "alert"]
    if not red:
        return "ok", "Guards: none red."
    red = [n if isinstance(n, str) and NAME.fullmatch(n) else "a guard" for n in red]
    rows_ok, numbers = covered(red, lead, now)
    text = f"Guards red: {', '.join(red)}."
    if numbers:
        names = ", ".join(n for n in red if n in rows_ok)
        text += f" Tickets open for {names}: {', '.join(f'#{n}' for n in numbers)}."
    left = [n for n in red if n not in rows_ok]
    if not left:
        return "done", text
    return "dilshan", f"{text} No ticket covers {', '.join(left)}: needs Dilshan."
