"""What the office tickets skill says about open PRs and pending tickets (#1247), built from Gitea's lists.

Moved out of `office_tickets.py` (#1750), which re-exports every name. Only titles are spoken, through
`clean_title`; bodies and comments are never read.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any

from ..watch.github import count_word
from ._office_status_text import CI_CHECK, _status_id, ci_newest, ci_red  # noqa: F401 - one copy (#1264), re-exported
from .office_control import PRIORITY, QUEUE
from .office_status import BUILDING_WORDS, SAY_TITLES, _cap, _labels, clean_title, stage_of

OPS = "office-ops"  # the Office ops issue holds the office's switches: it isn't work waiting
CLASH, SENT_BACK, READY = "merge-conflict", "changes-requested", "ready-to-merge"
SAY_MILESTONES = 3
STAGES = (("In progress", "in progress"), ("In review", "in review"), ("Queued", "queued"), ("Blocked", "blocked"),
          ("Backlog", "in the backlog"))


def _short(title: Any) -> str:
    """A cleaned title cut to 8 words, "" when none is fit to speak."""
    return " ".join(clean_title(title).split()[:BUILDING_WORDS]).strip(" ,.;:-")


def _created(pr: dict) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(pr.get("created_at")).replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def _age(days: int) -> str:
    if days < 1:
        return "less than a day old"
    return "one day old" if days == 1 else f"{count_word(days)} days old"


def _oldest_line(prs: list[dict], now: datetime) -> str:
    dated = [(when, p) for p in prs if (when := _created(p)) is not None]
    if not dated:
        return ""
    when, pr = min(dated, key=lambda d: d[0])
    number, title = pr.get("number"), _short(pr.get("title"))
    name = ", ".join(part for part in (f"PR {number}" if isinstance(number, int) else "", title) if part)
    age = _age((now - when).days)
    return f"The oldest is {name}, {age}." if name else f"The oldest is {age}."


def _stuck(pr: dict) -> bool:
    return pr.get("mergeable") is False or bool(_labels(pr) & {CLASH, SENT_BACK})


def prs_line(prs: list[dict], red: set[int], unread: int, more: bool, now: datetime) -> str:
    """ "Seven open PRs. The oldest is PR 883, ..., eight days old. Four stuck, one with red checks, two waiting
    for review." `red` holds the indexes in `prs` with red checks; `unread` counts the PRs whose checks weren't read."""
    if not prs:
        return "No open PRs."
    total = f"{len(prs)} or more" if more else _cap(count_word(len(prs)))
    parts = [f"{total} open PRs." if len(prs) != 1 else "One open PR."]
    if oldest := _oldest_line(prs, now):
        parts.append(oldest)
    stuck = redded = waiting = 0
    for i, pr in enumerate(prs):
        if _stuck(pr):
            stuck += 1
        elif i in red:
            redded += 1
        elif not pr.get("draft") and READY not in _labels(pr):
            waiting += 1
    counts = [f"{count_word(n)} {what}" for n, what in ((stuck, "stuck"), (redded, "with red checks"),
                                                        (waiting, "waiting for review")) if n]
    if counts:
        parts.append(_cap(", ".join(counts)) + ".")
    if unread:
        parts.append(f"I couldn't read the checks on {count_word(unread)} of them.")
    return " ".join(parts)


def _stage(issue: dict) -> str:
    labels = _labels(issue)
    stage = stage_of(labels)
    if stage != "Other":
        return stage
    return "Queued" if QUEUE in labels else "Backlog"


def _milestones_line(tickets: list[dict]) -> str:
    """ "Nine in Earning, one in v0.1.0, forty with no milestone." "" when no ticket has a milestone."""
    named: Counter[str] = Counter()
    other = none = 0
    for issue in tickets:
        milestone = issue.get("milestone")
        if not isinstance(milestone, dict):
            none += 1
        elif title := _short(milestone.get("title")):
            named[title] += 1
        else:
            other += 1
    if not named and not other:
        return ""
    top = named.most_common(SAY_MILESTONES)
    other += sum(named.values()) - sum(n for _, n in top)
    parts = [f"{count_word(n)} in {title}" for title, n in top]
    if other:
        parts.append(f"{count_word(other)} in other milestones")
    if none:
        parts.append(f"{count_word(none)} with no milestone")
    return _cap(", ".join(parts)) + "."


def _top_line(tickets: list[dict]) -> str:
    order = {stage: i for i, (stage, _) in enumerate(STAGES)}
    ranked = sorted(tickets, key=lambda i: (PRIORITY not in _labels(i), order[_stage(i)],
                                            i["number"] if isinstance(i.get("number"), int) else 0))
    names = [title for i in ranked if (title := _short(i.get("title")))][:SAY_TITLES]
    return f"Top of the list: {'; '.join(names)}." if names else ""


def tickets_line(issues: list[dict], more: bool) -> str:
    """ "Fifty pending tickets: two in progress, ... Nine in Earning, ... Top of the list: ...; ...; ..." """
    tickets = [i for i in issues if not i.get("pull_request") and OPS not in _labels(i)]
    if not tickets:
        return "No pending tickets."
    stages = Counter(_stage(i) for i in tickets)
    counts = ", ".join(f"{count_word(stages[stage])} {said}" for stage, said in STAGES if stages[stage])
    total = f"{len(tickets)} or more" if more else _cap(count_word(len(tickets)))
    head = f"{total} pending tickets: {counts}." if len(tickets) != 1 else f"One pending ticket, {counts}."
    return " ".join(part for part in (head, _milestones_line(tickets), _top_line(tickets)) if part)
