"""The office queue top-up's readers: Gitea's answers, the repo variables and its own log (moved out in #1773).

scripts/office_queue_topup.py re-exports the names here, so `from scripts.office_queue_topup import ...` keeps working.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from arvex.watch.gitea import GiteaError
from arvex.watch.office_read import ReadOnlyGitea, linked_tickets, parse_autopilot
from scripts.office_manager import Ticket, allowed_milestones, linked_issues
from scripts.office_queue_topup_pick import AUTO_QUEUE_VAR, HOUR, Office, Settings, Unreadable, safe

_PART_OF = re.compile(r"\bpart\s+of\s+#(\d{1,6})\b", re.IGNORECASE)
LOG_CAP = 256 * 1024  # bytes; past this only the newer half is kept


def write_log(path: Path, line: str) -> None:
    """Add one line to the log. Raises OSError. Past LOG_CAP only the newer half stays, so it can't grow for good."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file() and path.stat().st_size > LOG_CAP:
        kept = path.read_bytes()[-LOG_CAP // 2:]
        path.write_bytes(kept[kept.find(b"\n") + 1:])
    with path.open("a", encoding="utf-8") as log:
        log.write(line + "\n")


def _logged(path: Path, line: str) -> bool:
    try:
        write_log(path, line)
    except OSError:
        return False
    return True


def added_in_the_last_hour(path: Path, now: datetime) -> int:
    """How many "queuing" lines the log holds from the hour up to `now`. Raises Unreadable if the log can't be read.
    A line that failed counts too: the cap is about tries, not luck."""
    if not path.is_file():
        return 0
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        raise Unreadable("the log can't be read") from None
    used = 0
    for line in text.splitlines():
        stamp, _, rest = line.partition(" ")
        when = _created({"created_at": stamp})
        if rest.startswith("queuing #") and when is not None and now - HOUR < when <= now:
            used += 1
    return used


def _labels(item: dict) -> set[str]:
    return {lab["name"] for lab in item.get("labels") or [] if isinstance(lab, dict) and "name" in lab}


def _created(item: dict) -> datetime | None:
    value = item.get("created_at")
    if not isinstance(value, str):
        return None
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo is not None else None


def ticket_from_gitea(item: dict) -> Ticket | None:
    """A Ticket from Gitea's issue JSON, or None for a PR or an answer of the wrong shape."""
    number = item.get("number")
    if not isinstance(number, int) or item.get("pull_request"):
        return None
    return Ticket(number=number, title=item.get("title") or "", body=item.get("body") or "",
                  author=(item.get("user") or {}).get("login", ""), labels=_labels(item),
                  milestone=(item.get("milestone") or {}).get("title", ""), created_at=_created(item))


def events_from_timeline(timeline: list[dict]) -> list[dict]:
    """The label events in Gitea's timeline, as `queued_by()` reads them (scripts/gitea/gh does the same)."""
    return [{"event": "labeled", "label": {"name": (t.get("label") or {}).get("name", "")},
             "actor": {"login": (t.get("user") or {}).get("login", "")}}
            for t in timeline if t.get("type") == "label" and t.get("body") == "1"]


async def _variable(reader: ReadOnlyGitea, name: str) -> str:
    """A repo variable's text. Unset (404) is empty, as it is for the manager; any other failure stops the run."""
    try:
        answer = await reader.get(f"/actions/variables/{name}")
    except GiteaError as exc:
        if exc.status == 404:
            return ""
        raise Unreadable(f"{name} failed ({exc.status})") from None
    value = answer.get("data") if isinstance(answer, dict) else None
    if not isinstance(value, str):
        raise Unreadable(f"{name} came back in an odd shape")
    return value


def _names(text: str) -> frozenset[str]:
    return allowed_milestones(text)


async def read_settings(reader: ReadOnlyGitea) -> Settings:
    owner = (await _variable(reader, "OFFICE_OWNER")).strip()
    # One list (#1593): what the manager may build is what the bot may queue. Empty queues nothing, though the
    # manager reads an empty list as every milestone. OFFICE_BOT_QUEUE_MILESTONES is only a mirror for the workflows.
    allowed = allowed_milestones(await _variable(reader, "OFFICE_MILESTONES"))
    if not owner:
        raise Unreadable("OFFICE_OWNER is empty")  # on Gitea the repo's owner is an org, so nobody would be Dilshan
    return Settings(owner, (await _variable(reader, "OFFICE_QUEUE_BOT")).strip(), allowed, allowed or None,
                    bool(parse_autopilot({"data": await _variable(reader, "OFFICE_AUTOPILOT")})),
                    auto_queue=(await _variable(reader, AUTO_QUEUE_VAR)).strip().lower() != "false")


def _pr_refs(prs: list[dict]) -> set[int]:
    """Every ticket an open PR names. Wider than the manager's list, which reads only "Closes #N" in a body: for a
    ticket to be queued, any open PR on it at all is one too many."""
    found = linked_issues([p.get("body") or "" for p in prs])
    for pr in prs:
        found |= linked_tickets(pr)
        found |= {int(n) for n in _PART_OF.findall(f"{pr.get('title') or ''}\n{pr.get('body') or ''}")}
    return found


async def _still_safe(reader: ReadOnlyGitea, t: Ticket, office: Office, s: Settings) -> bool:
    """Read the ticket again just before it is queued: someone may have held, closed or queued it since.

    Only the ticket is read again. The open PRs and dependencies in `office` are from the start of the run, so a PR
    opened on it in the last few seconds is not seen. The window is short, and the hourly run and MAX_PER_RUN
    limit it."""
    try:
        item = await reader.get(f"/issues/{t.number}")
    except GiteaError:
        return False
    fresh = ticket_from_gitea(item) if isinstance(item, dict) and item.get("state") == "open" else None
    return fresh is not None and safe(fresh, office, s)
