"""The office board's fields, options and the rules for each ticket's stage and details (moved out in #1773).

scripts/office_board.py re-exports the names here, so `from scripts.office_board import ...` keeps working.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

try:
    from scripts.office_manager import IN_PROGRESS, IN_REVIEW, QUEUE, developer_of
except ImportError:  # run as a script: scripts/ is on the path
    from office_manager import IN_PROGRESS, IN_REVIEW, QUEUE, developer_of

STAGE = "Stage"
DEVELOPER = "Developer"
TYPE = "Kind"  # not "Type": GitHub Projects has a built-in Type field for issue types
SIZE = "Size"
EPIC = "Epic"
AREA = "Area"
ETA = "ETA"
TEXT_FIELDS = (EPIC, AREA, ETA)
TYPES = {
    "Epic": ("PINK", "A whole phase or big feature, split into tickets"),
    "Feature": ("BLUE", "Something new for ARVEX or the office"),
    "Bug": ("RED", "Something broken"),
    "Docs": ("GRAY", "Documentation or a design note"),
    "Idea": ("PURPLE", "Proposed by the office"),
    "Task": ("GRAY", "Anything else"),
}
SIZES = {
    "S": ("GREEN", "Small: one short PR"),
    "M": ("YELLOW", "Medium"),
    "L": ("ORANGE", "Large: should be split"),
}
_SIZE = re.compile(r"\*\*Size:\*\*\s*([SML])\b|\bSize:\s*\(?([SML])\b")
_ETA = re.compile(r"\*\*ETA:\*\*\s*([^·\n]+)|\bETA:\s*([^·\n.]+)")
_EPIC = re.compile(r"\bepic #(\d+)", re.IGNORECASE)
_AREA = re.compile(r"area:\s*\*\*(.+?)\*\*", re.IGNORECASE)
STAGES = {
    "Ideas": ("PURPLE", "Proposed by the office; Dilshan adds office-queue to build one"),
    "Backlog": ("GRAY", "Planned, not started yet"),
    "In progress": ("YELLOW", "A developer is building it"),
    "In review": ("BLUE", "The PR is with the review desk"),
    "Blocked": ("RED", "Needs Dilshan: blocked, needs info, or failed twice"),
    "Done": ("GREEN", "Merged and closed"),
}
DONE_DAYS = 7  # closed tickets this recent are added, so the Done column shows recent work


def stage_of(issue: dict) -> str:
    """The board stage for an issue from `gh issue list` JSON (state and labels)."""
    labels = {label["name"] for label in issue.get("labels", [])}
    if issue.get("state", "").upper() == "CLOSED":
        return "Done"
    if IN_PROGRESS in labels:
        return "In progress"
    if IN_REVIEW in labels:
        return "In review"
    if labels & {"blocked", "needs-info"} or {"office-failed", "office-retried"} <= labels:
        return "Blocked"
    if "idea" in labels and QUEUE not in labels:
        return "Ideas"
    return "Backlog"


def details_of(issue: dict, titles: dict[int, str]) -> dict[str, str]:
    """Type, Size, Epic, Area and ETA from an issue's labels and body. titles maps issue
    numbers to titles, so the Epic field reads "#161 Epic: Phase 3 ..." and not just a number."""
    labels = {label["name"] for label in issue.get("labels", [])}
    body = issue.get("body") or ""
    if "epic" in labels or issue.get("title", "").lower().startswith("epic"):
        kind = "Epic"
    elif "bug" in labels:
        kind = "Bug"
    elif "idea" in labels and not labels & {"feature", "documentation"}:
        kind = "Idea"
    elif "feature" in labels:
        kind = "Feature"
    elif "documentation" in labels:
        kind = "Docs"
    else:
        kind = "Task"
    size = next((label.split(":", 1)[1].strip().upper() for label in sorted(labels) if label.startswith("size:")), "")
    if not size and (match := _SIZE.search(body)):
        size = match.group(1) or match.group(2)
    epic = ""
    if kind != "Epic" and (match := _EPIC.search(body)):
        number = int(match.group(1))
        epic = f"#{number} {titles[number]}" if number in titles else f"#{number}"
    eta = _ETA.search(body)
    area = _AREA.search(body)
    return {TYPE: kind, SIZE: size, EPIC: epic,
            AREA: area.group(1).strip() if area else "",
            ETA: (eta.group(1) or eta.group(2)).strip().rstrip("*").strip() if eta else ""}


def on_board(issue: dict, now: datetime) -> bool:
    """Open tickets, epics included, and tickets closed in the last DONE_DAYS days."""
    if issue.get("state", "").upper() != "CLOSED":
        return True
    closed = issue.get("closedAt")
    return bool(closed) and now - datetime.fromisoformat(closed.replace("Z", "+00:00")) <= timedelta(days=DONE_DAYS)


def board_changes(issues: list[dict], items: dict[int, dict], now: datetime,
                  titles: dict[int, str] | None = None) -> list[tuple[int, str, str]]:
    """What to change: (issue number, field, value) for each field that differs. items maps
    an issue number already on the board to its current {"Stage": ..., "Developer": ..., ...};
    an issue missing from items gets added first. Value "" clears the field."""
    titles = titles if titles is not None else {i["number"]: i.get("title", "") for i in issues}
    changes = []
    for issue in sorted(issues, key=lambda i: i["number"]):
        if not on_board(issue, now):
            continue
        labels = {label["name"] for label in issue.get("labels", [])}
        want = {STAGE: stage_of(issue), DEVELOPER: developer_of(labels), **details_of(issue, titles)}
        have = items.get(issue["number"], {})
        changes += [(issue["number"], name, value) for name, value in want.items() if have.get(name, "") != value]
    return changes
