"""HQ INBOX (#1185) and ANSWERED (#1484): grouping the waiting issues and spotting Dilshan's answers. Pure, no
network; scripts/hq_data.py reads Gitea and re-exports these names (moved here in #1772)."""

from __future__ import annotations

import json
import re
from pathlib import Path

INBOX_LABEL = "waiting-on-dilshan"
LATER_LABEL = "discuss-later"
GROUPS = ("PRESS SUBMIT", "APPROVE LOOKS", "TYPE PASSWORD-CODE", "DECIDE")
LATER = "DISCUSS LATER"
_GROUP_WORDS = {"PRESSSUBMIT": "PRESS SUBMIT", "SUBMIT": "PRESS SUBMIT", "APPROVELOOKS": "APPROVE LOOKS",
                "APPROVE": "APPROVE LOOKS", "LOOKS": "APPROVE LOOKS", "TYPEPASSWORDCODE": "TYPE PASSWORD-CODE",
                "TYPEAPASSWORDORCODE": "TYPE PASSWORD-CODE", "TYPEPASSWORDORCODE": "TYPE PASSWORD-CODE",
                "TYPEPASSWORD": "TYPE PASSWORD-CODE", "TYPECODE": "TYPE PASSWORD-CODE",
                "PASSWORD": "TYPE PASSWORD-CODE", "CODE": "TYPE PASSWORD-CODE", "DECIDE": "DECIDE",
                "DISCUSSLATER": LATER}
_INBOX_LINE = re.compile(r"^\s*inbox\s*:\s*(.+?)\s*$", re.IGNORECASE)
ANSWER_PREFIX = 'Dilshan: "'  # the coordinator quotes his chat words on a line starting with this (#1484)


# ---- INBOX ---------------------------------------------------------------------------------------------------
def inbox_group(body: str | None) -> str:
    """The group from an `inbox: <GROUP>` first line; DECIDE when there is none or it isn't a known group."""
    first = next((line for line in (body or "").splitlines() if line.strip()), "")
    match = _INBOX_LINE.match(first)
    if not match:
        return "DECIDE"
    key = re.sub(r"[^A-Z]", "", match.group(1).upper())
    return _GROUP_WORDS.get(key, "DECIDE")


def _labels(issue: dict) -> set[str]:
    return {str(label.get("name", "")) for label in issue.get("labels") or [] if isinstance(label, dict)}


def inbox_items(waiting: list[dict], later: list[dict]) -> list[dict]:
    """Open issues waiting on Dilshan, grouped, newest first in each group. Gitea ignores a label filter it
    doesn't know, so each issue's own labels are checked again here."""
    out, seen = [], set()
    for issues, label in ((waiting, INBOX_LABEL), (later, LATER_LABEL)):
        for issue in issues:
            n = issue.get("number")
            if not isinstance(n, int) or n in seen or issue.get("pull_request") or issue.get("state", "open") != "open":
                continue
            if label not in _labels(issue):
                continue
            seen.add(n)
            group = inbox_group(issue.get("body")) if label == INBOX_LABEL else LATER
            out.append({"number": n, "title": str(issue.get("title") or ""), "group": group,
                        "updated_at": issue.get("updated_at") or ""})
    order = {g: i for i, g in enumerate(GROUPS + (LATER,))}
    out.sort(key=lambda x: (order[x["group"]], -x["number"]))
    return out


def answered_at(comments: list[dict], owner_login: str, bots: frozenset[str] = frozenset()) -> str | None:
    """When Dilshan answered, if the newest comment (Gitea lists them oldest first) is his answer: written by him,
    or an office login (`bots`) quoting him on a line starting `Dilshan: "`. An office comment after it
    means the office has picked it up again (a new question), so the ticket isn't answered.
    None when there is no answer."""
    last = next((c for c in reversed(comments) if isinstance(c, dict)), None)
    if last is None:
        return None
    user = last.get("user")
    login = str(user.get("login") or "") if isinstance(user, dict) else ""
    quoted = any(line.strip().lstrip(">").lstrip().startswith(ANSWER_PREFIX)
                 for line in str(last.get("body") or "").splitlines())
    if (owner_login and login.lower() == owner_login.lower()) or (quoted and login in bots):
        return str(last.get("created_at") or "")
    return None


def split_answered(items: list[dict], comments: dict[int, list[dict]],
                   owner_login: str, bots: frozenset[str] = frozenset()) -> tuple[list[dict], list[dict]]:
    """(still open, answered) from inbox_items(): a waiting-on-dilshan ticket Dilshan has already answered leaves the
    inbox and goes to the answered list (#1484). DISCUSS LATER items and tickets with no comments read stay open."""
    still, answered = [], []
    for item in items:
        when = None if item["group"] == LATER else answered_at(comments.get(item["number"], []), owner_login, bots)
        if when is None:
            still.append(item)
        else:
            answered.append({"number": item["number"], "title": item["title"], "answered_at": when})
    answered.sort(key=lambda x: -x["number"])
    return still, answered


def last_good_inbox(path: Path) -> tuple[list[dict], str, list[dict]] | None:
    """The inbox, its time and its answered list from the previous hq-extra.json, if that file holds a real inbox;
    else None. A file from before #1484 has no answered list: that is an empty one."""
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
        items = old["inbox"]
        when = old.get("inbox_last_ok") or (None if old.get("inbox_error") else old["updated_at"])
        answered = old.get("answered_waiting") or []
    except (KeyError, TypeError, AttributeError, OSError, ValueError):
        return None
    if not isinstance(items, list) or not isinstance(when, str):
        return None
    answered = answered if isinstance(answered, list) else []
    return [i for i in items if isinstance(i, dict)], when, [a for a in answered if isinstance(a, dict)]
