"""Tickets held in `in-review` with no open PR (#2274): which the manager releases, why, and which loop.

The wrap-up adds `in-review` after every developer run, with or without a PR, and nothing takes it off when a
"Part of #N" PR merges, so on 30 Nov over 40 tickets froze. A ticket with no open PR goes back to the queue: at once
when its last PR merged, else once `in-review` is over an hour old. One released twice with no new PR in between is
not released again: the health page names it instead, so a ticket can't loop. This widens orphans_to_release
(#1578), which saw only closed PRs.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from .eligibility import CLOSED_PR_LIMIT, ORPHAN_AFTER, ORPHAN_HOLDS, _replaces, linked_issues, open_pr_links
from .model import BOT_AUTHORS, IN_REVIEW, Ticket

WAITING_ON_DILSHAN = "waiting-on-dilshan"
RELEASE_HOLDS = ORPHAN_HOLDS | {WAITING_ON_DILSHAN}  # a ticket waiting on purpose is never released
MAX_RELEASES = 2  # releases with no new PR in between; after that the health page names the ticket


@dataclass
class Release:
    ticket: Ticket
    reason: str  # for the comment and the log, e.g. "no open PR; last PR #12 merged"


def _when(stamp: str | None) -> datetime | None:
    """A GitHub or Gitea time, or None when missing or odd, so one bad stamp only skips its own ticket (lesson 24)."""
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00")) if stamp else None
    except (AttributeError, ValueError):
        return None


def _label_times(events: list[dict], kind: str, by: frozenset[str] | None = None) -> list[datetime]:
    """When `in-review` was added ("labeled") or taken off ("unlabeled"), from the issue's events; only by those
    logins when `by` is given."""
    return [at for e in events if e.get("event") == kind and (e.get("label") or {}).get("name") == IN_REVIEW
            and (by is None or (e.get("actor") or {}).get("login", "") in by)
            if (at := _when(e.get("created_at")))]


def review_since(events: list[dict], updated_at: datetime | None) -> datetime | None:
    """When `in-review` was last added, from its label event, or the issue's updatedAt when no event says."""
    return max(_label_times(events, "labeled"), default=None) or updated_at


def last_pr(number: int, closed_prs: list[dict]) -> dict | None:
    """The newest closed or merged PR for the ticket: its "Closes #N", "Part of #N" or office/issue-N branch."""
    return max((p for p in closed_prs if number in open_pr_links([p])), key=lambda p: p["number"], default=None)


def release_reason(last: dict | None) -> str:
    if last is None:
        return f"no open PR, and none among the newest {CLOSED_PR_LIMIT} closed ones"
    return f"no open PR; last PR #{last['number']} {'merged' if last.get('mergedAt') else 'closed without merging'}"


def stale_reviews(open_issues: list[Ticket], *, open_prs: list[dict], closed_prs: list[dict], now: datetime,
                  events_of: Callable[[int], list[dict]]) -> tuple[list[Release], list[Ticket]]:
    """The in-review tickets to release, and those that loop (released MAX_RELEASES times since their last PR opened).

    A ticket qualifies when no open PR names it, it carries none of RELEASE_HOLDS, and either its last PR merged
    (a "Part of #N": released at once) or its last PR (if any) closed over ORPHAN_AFTER ago and `in-review` is older
    than that too. Its events are read only then, through events_of. A ticket a merged PR closes is left to
    finished(), and one whose closed PR another PR replaced is left alone (#1578). closed_prs hold number,
    body, headRefName, createdAt, closedAt and mergedAt.
    """
    bodies = [p.get("body") or "" for p in (*open_prs, *closed_prs)]
    linked = open_pr_links(open_prs)
    release: list[Release] = []
    looping: list[Ticket] = []
    for t in open_issues:
        if IN_REVIEW not in t.labels or t.labels & RELEASE_HOLDS or t.number in linked:
            continue
        last = last_pr(t.number, closed_prs)
        if last and last.get("mergedAt") and t.number in linked_issues([last.get("body") or ""]):
            continue  # done: the manager closes it
        if last and not last.get("mergedAt") and _replaces(bodies, last["number"]):
            continue  # only the newest PR is asked on purpose: an older replaced one says nothing about it
        # A merged "Part of" PR leaves the rest of the ticket to build: no grace, it goes back this round. A PR
        # closed unmerged, or none at all, waits the hour, so a replacement PR can still open.
        merged = bool(last and last.get("mergedAt"))
        closed = _when(last.get("closedAt")) if last else None
        if not merged and closed and now - closed <= ORPHAN_AFTER:
            continue
        events = events_of(t.number)
        since = review_since(events, t.updated_at)
        if not merged and (since is None or now - since <= ORPHAN_AFTER):
            continue
        opened = _when(last.get("createdAt")) if last else None
        # Only the office's removals count: Dilshan taking the label off by hand to re-run a ticket is no loop.
        released = [at for at in _label_times(events, "unlabeled", BOT_AUTHORS) if opened is None or at > opened]
        if len(released) >= MAX_RELEASES:
            looping.append(t)
        else:
            release.append(Release(t, release_reason(last)))
    return release, looping
