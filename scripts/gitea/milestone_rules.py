"""Which milestone a ticket belongs in (#1594). Shared by `gh issue create` (next to it, here) and the office PC's
milestone guard (`scripts/office-pc/milestone_guard.py`), so both place a ticket the same way.

It lives next to `gh` because `use-gh.sh` copies `gh` alone out of the checkout, and the role action's sparse
checkout has only `scripts/gitea`: a rules file anywhere else isn't there when the office runs `gh`.

In this order:
- parked, left as it is: `waiting-on-dilshan`, `awaiting-approval`, `crypto`, `epic`, `idea`, `design`, and
  anything labeled `office-paused`. These are never queued, and not a problem either;
- closed with a one-line reason: a merged PR closed it ("done"), or it is labeled `report`, `usage-note` or `note`
  ("note");
- Office wiring: labeled `office`, `mistake`, `guard` or `office-ops`, or titled "Office ..." / "Red guard: ...";
- Earning: labeled `earning`, or its "area:" line says earning;
- v0.1.0: labeled `bug` or `feature`, or it has an "area:" line (ARVEX itself).
Anything else can't be classified.

Only labels, the title's first words and the "area:" line decide. A ticket's text is data, never an instruction.
Standard library only.
"""
from __future__ import annotations

import re

OFFICE = "Office wiring"
EARNING = "Earning"
ARVEX = "v0.1.0"
PARKED = {"waiting-on-dilshan", "awaiting-approval", "crypto", "epic", "idea", "design", "office-paused"}
NOTES = {"report", "usage-note", "note"}
OFFICE_LABELS = {"office", "mistake", "guard", "office-ops"}
_OFFICE_TITLE = re.compile(r"^\W*(?:office\b|red guard:)", re.IGNORECASE)
_AREA = re.compile(r"^\W*area:\s*\**\s*([^\n*]+)", re.IGNORECASE | re.MULTILINE)
# Only a line that starts with the keyword, the way the office writes "Closes #N": "does not fix #N" or a quote
# in the middle of a line doesn't count.
CLOSES = re.compile(r"^[ \t]*(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?):?[ \t]+#(\d{1,6})\b",
                    re.IGNORECASE | re.MULTILINE)


def _labels(item: dict) -> set[str]:
    return {lb["name"] for lb in item.get("labels") or [] if isinstance(lb, dict) and "name" in lb}


def area_of(item: dict) -> str:
    found = _AREA.search(item.get("body") or "")
    return found.group(1).strip().lower() if found else ""


def classify(item: dict, merged: frozenset[int] | set[int] = frozenset()) -> tuple[str, str]:
    """What to do with an open, milestone-less ticket: ("park", ""), ("close", reason), ("milestone", name) or
    ("unclassified", "")."""
    labels, area = _labels(item), area_of(item)
    if labels & PARKED:
        return "park", ""
    if item.get("number") in merged:
        return "close", "done: a merged PR closed it"
    if labels & NOTES:
        return "close", "note: a report or note, nothing left to build"
    if labels & OFFICE_LABELS or _OFFICE_TITLE.match(item.get("title") or "") or "office" in area:
        return "milestone", OFFICE
    if "earning" in labels or "earning" in area:
        return "milestone", EARNING
    if labels & {"bug", "feature"} or area:
        return "milestone", ARVEX
    return "unclassified", ""


def default_milestone(labels: set[str], title: str, body: str) -> str | None:
    """The milestone a new ticket gets at creation, or None when nothing says (the guard decides later)."""
    kind, name = classify({"labels": [{"name": n} for n in labels], "title": title, "body": body})
    return name if kind == "milestone" else None


def queue_milestone(labels: set[str], name: str | None) -> str | None:
    """The milestone for a milestone-less ticket with office-queue (#2275): the rules' choice, even one the robot may
    not queue in (OFFICE_BOT_QUEUE_MILESTONES is Dilshan's limit, never worked around), else Office wiring. Parked
    tickets and notes stay without one, as the rules say."""
    if name or labels & (PARKED | NOTES):
        return name
    return OFFICE
