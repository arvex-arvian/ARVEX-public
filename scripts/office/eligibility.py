"""Which tickets the manager may start: eligibility, the office's own tickets, risky words."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import datetime, timedelta

from .model import (
    _BUG_TITLE,
    _CLOSES,
    _OPUS_TITLE,
    _RISKY,
    BOT_AUTHORS,
    FAILED,
    HOLD_LABELS,
    IN_PROGRESS,
    IN_REVIEW,
    NEEDS_INFO,
    OFFICE_KINDS,
    OFFICE_OPS,
    OPUS,
    QUEUE,
    RETRIED,
    ROLE_KINDS,
    Ticket,
)


def linked_issues(pr_bodies: list[str]) -> set[int]:
    """Issues an open PR already closes, so nobody starts them twice."""
    found: set[int] = set()
    for body in pr_bodies:
        found.update(int(n) for n in _CLOSES.findall(body or ""))
    return found


_PART_OF = re.compile(r"\bpart\s+of\b[:*\s]*#(\d{1,6})\b", re.IGNORECASE)
_OFFICE_BRANCH = re.compile(r"^office/issue-(\d{1,6})(?:$|[-/])")


def open_pr_links(prs: list[dict]) -> set[int]:
    """Tickets an open PR works on: its "Closes #N", its "Part of #N" (the fallback PR body, #2098) or its
    office/issue-N head branch (#2199). For open PRs only: a merged "Part of" PR never closes its ticket, so
    `finished()` keeps reading "Closes" alone."""
    found = linked_issues([p.get("body") or "" for p in prs])
    for p in prs:
        found |= {int(n) for n in _PART_OF.findall(p.get("body") or "")}
        if branch := _OFFICE_BRANCH.match(p.get("headRefName") or ""):
            found.add(int(branch.group(1)))
    return found


def finished(issues: list[Ticket], merged_pr_bodies: list[str]) -> list[Ticket]:
    """Open tickets that a merged PR closes. GitHub does not close them when the
    office's own token merges the PR, so the manager closes them."""
    done = linked_issues(merged_pr_bodies)
    return [t for t in issues if t.number in done]


# Labels that hold a ticket on purpose: the manager never moves a ticket that carries one (#1578).
ORPHAN_HOLDS = frozenset({"blocked", NEEDS_INFO, "epic", "wontfix", IN_PROGRESS})
ORPHAN_AFTER = timedelta(hours=1)
CLOSED_PR_LIMIT = 200  # newest closed PRs read; a ticket whose PR is older counts as having none (#2274)


def _replaces(bodies: Sequence[str], number: int) -> bool:
    """True when a PR body says it replaces or supersedes PR number."""
    pattern = re.compile(rf"\b(?:replaces?|supersed(?:es?|ed))\b[^\n#]{{0,30}}#{number}\b", re.IGNORECASE)
    return any(pattern.search(body or "") for body in bodies)


def orphans_to_release(open_issues: list[Ticket], *, open_prs: list[dict], closed_prs: list[dict],
                       merged_prs: list[dict], now: datetime) -> list[Ticket]:
    """In-review tickets whose last PR was closed unmerged over an hour ago and that nothing replaced.

    Each PR is a dict with number, body and (closed) closedAt. A ticket with an open PR, a merged PR, or
    no PR at all is left alone, and so is one a PR body says was replaced (#1578).
    """
    all_bodies = [p.get("body") or "" for p in (*open_prs, *closed_prs, *merged_prs)]
    linked = open_pr_links(open_prs) | linked_issues([p.get("body") or "" for p in merged_prs])  # not orphaned
    released: list[Ticket] = []
    for t in open_issues:
        if IN_REVIEW not in t.labels or t.labels & ORPHAN_HOLDS or t.number in linked:
            continue
        mine = [p for p in closed_prs if t.number in linked_issues([p.get("body") or ""]) and not p.get("mergedAt")]
        if not mine:
            continue
        last = max(mine, key=lambda p: p["number"])
        closed = last.get("closedAt")
        if not closed or now - datetime.fromisoformat(closed.replace("Z", "+00:00")) <= ORPHAN_AFTER:
            continue
        if any(_replaces(all_bodies, p["number"]) for p in mine):
            continue
        released.append(t)
    return released


def eligible(t: Ticket, *, owner: str, pr_linked: set[int], stuck: set[int], open_numbers: set[int],
             milestones: set[str] | None, build_ideas: bool, build_role_tickets: bool, build_role_bugs: bool) -> bool:
    """Whether the manager may start this ticket, slots allowing. The queue top-up asks this too (#1300), so what it
    queues is what gets built."""
    def office_idea() -> bool:
        return office_ticket_ok(t, owner, build_ideas=build_ideas, build_role_tickets=build_role_tickets,
                                build_role_bugs=build_role_bugs)

    if (t.author != owner and not t.queued_by_owner and not office_idea()) or t.title.lower().startswith("epic"):
        return False
    if t.labels & HOLD_LABELS or t.number in pr_linked or t.number in stuck:
        return False
    if FAILED in t.labels and RETRIED in t.labels:
        return False  # failed twice: waits for Dilshan
    # No milestone list means every milestone, so the office rolls into the next phase on its own.
    in_scope = bool(t.milestone) if milestones is None else t.milestone in milestones
    if QUEUE not in t.labels and not in_scope and not office_idea():
        return False
    return not (t.depends_on & open_numbers)


def risky(t: Ticket) -> bool:
    """Whether a ticket touches what the office may not change on its own (_RISKY)."""
    return bool(_RISKY.search(f"{t.title}\n{t.body}"))


def is_bug(t: Ticket) -> bool:
    """A bug ticket: the bug label, or a "Bug: ..." or "Idea: Fix ..." title."""
    return "bug" in t.labels or bool(_BUG_TITLE.match(t.title))


def office_ticket_ok(t: Ticket, owner: str, *, build_ideas: bool, build_role_tickets: bool,
                     build_role_bugs: bool = False) -> bool:
    """Whether the office may build one of its own tickets without Dilshan queueing it. The manager and
    office.yml (through --office-ticket) both use this, so they always agree.

    It must be an "Idea: " (with build_ideas), "Bug: " or "Feature: " (with build_role_tickets) ticket
    with the matching label, filed by the office, never the COO's issue, never edited or retitled, and
    with no comments from anyone but Dilshan or the office. It must also stay away from workflows,
    secrets, the network, the microphone and running commands, since roles read outside text and any
    role can file a ticket with any label. build_role_bugs allows role-filed "Bug: " tickets alone."""
    kinds = [label for label, prefix in OFFICE_KINDS.items() if label in t.labels and t.title.startswith(prefix)]

    def allowed_kind(kind: str) -> bool:
        if kind not in ROLE_KINDS:
            return build_ideas
        return build_role_tickets or (kind == "bug" and build_role_bugs)

    allowed = [k for k in kinds if allowed_kind(k)]
    if not allowed or t.author not in BOT_AUTHORS or OFFICE_OPS in t.labels:
        return False
    if not t.commenters <= BOT_AUTHORS | {owner} or t.touched:
        return False
    # Any role can file a ticket with any label, so the word check covers ideas too.
    return not risky(t)


def wants_opus(t: Ticket) -> bool:
    """True for a ticket that should have the opus label and doesn't yet."""
    return OPUS not in t.labels and ("epic" in t.labels or bool(_OPUS_TITLE.match(t.title)))
