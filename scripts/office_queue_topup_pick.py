"""The office queue top-up's settings, ready count, picking order and texts (moved out of office_queue_topup.py, #1773).

scripts/office_queue_topup.py re-exports the names here, so `from scripts.office_queue_topup import ...` keeps working.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import Any

from scripts.office_manager import IN_PROGRESS, NO_FIXED_SLOTS, QUEUE, Ticket, eligible, queue_counts, small_mode
from scripts.office_queue_topup_holds import hold_reason

TARGET_READY = 10  # top up to this many ready tickets
MAX_PER_RUN = 3  # small steps, so usage turns into merges and not a burst (#1586)
MAX_PER_HOUR = 6  # counted from the log, so it holds across runs
HOUR = timedelta(hours=1)
STALE_AFTER = timedelta(days=60)  # older than this, a ticket is queued only if it has a design note
AUTO_QUEUE_VAR = "OFFICE_AUTO_QUEUE"  # "false" switches the top-up off; unset or anything else leaves it on
PRIORITY = "priority: high"
DRY_BELOW = 3  # nothing added while fewer than this are ready: push
QUEUE_DRY = "queue_dry"
DRY_AFTER = timedelta(hours=2)  # dry this long, with a slot free, before the one push (#1593)
QUEUE_UNREADABLE = "queue_unreadable"  # Gitea couldn't be read UNREADABLE_RUNS runs in a row (#1725)
UNREADABLE_RUNS = 3
TOPUP_IDS = frozenset({QUEUE_DRY, QUEUE_UNREADABLE})
LOG_FILE = "office_topup.log"
TITLE_CHARS = 120
# A design note: a comment headed "design" (or by the architect or tech lead), or one that says "design note".
_DESIGN_NOTE = re.compile(r"^\W*#+\s*(?:design\w*|solution-architect|tech-lead)\b|\bdesign note\b",
                          re.IGNORECASE | re.MULTILINE)
NOTE_AUTHORS = frozenset({"gitea-actions"})  # besides the owner and the bot: the office's own comments
TOPPED_UP = "topped up automatically"  # in every top-up comment: how a re-run knows it already left one


class Unreadable(Exception):
    """A read failed or was cut short, so nothing can be called safe. The message is safe to print."""


@dataclass(frozen=True)
class Settings:
    """The manager's own repo variables, so both judge a ticket the same way."""

    owner: str
    bot: str
    bot_milestones: frozenset[str]
    milestones: frozenset[str] | None  # None: every milestone
    autopilot: bool
    # The manager's developer slots: office-manager.yml sets OFFICE_SLOTS to 0 (no fixed number), so the repo
    # variable is never read; `free_slots` applies the office-small limit on top, as the manager does.
    slots: int = NO_FIXED_SLOTS
    auto_queue: bool = True  # OFFICE_AUTO_QUEUE: only the text "false" turns it off

    @property
    def on(self) -> bool:
        return self.autopilot and bool(self.bot) and bool(self.bot_milestones)


@dataclass(frozen=True)
class Office:
    """What one run read. `tickets` are the open ones the manager would look at."""

    tickets: tuple[Ticket, ...]
    open_prs: frozenset[int]
    pr_linked: frozenset[int]
    unread_timelines: tuple[int, ...] = ()  # queued tickets whose timeline couldn't be read: their label doesn't count


@dataclass(frozen=True)
class Result:
    """What one run did. `ready` None: it couldn't read the office, or it is off, so no push can come of it."""

    ready: int | None
    free_slots: int = 0
    added: tuple[int, ...] = ()
    planned: tuple[int, ...] = ()  # a dry run's list
    note: str = ""


def _starts(t: Ticket, office: Office, s: Settings) -> bool:
    """The manager's `eligible()`, with its office-ticket routes off: only a label or Dilshan's own ticket counts."""
    return eligible(t, owner=s.owner, pr_linked=set(office.pr_linked), stuck=set(),
                    open_numbers={x.number for x in office.tickets} | set(office.open_prs),
                    milestones=None if s.milestones is None else set(s.milestones),
                    build_ideas=False, build_role_tickets=False, build_role_bugs=False)


def ready_count(office: Office, s: Settings) -> int:
    """Tickets the manager could start now."""
    return sum(1 for t in office.tickets if _starts(t, office, s))


def free_slots(office: Office, s: Settings) -> int:
    """Developer slots the manager has free, counted its way: office-small caps them, and a ticket whose PR is open
    holds none (scripts/office/plan.py)."""
    slots = small_mode(list(office.tickets), s.slots, 0)[0]
    building = sum(1 for t in office.tickets if IN_PROGRESS in t.labels and t.number not in office.pr_linked)
    return max(slots - building, 0)


def would_start(t: Ticket, office: Office, s: Settings) -> bool:
    """Whether the manager would start this ticket once the bot has queued it."""
    queued = queue_counts(s.bot, s.owner, t.milestone, bot=s.bot, bot_milestones=set(s.bot_milestones))
    return queued and _starts(replace(t, labels=t.labels | {QUEUE}, queued_by_owner=True), office, s)


def safe(t: Ticket, office: Office, s: Settings) -> bool:
    return QUEUE not in t.labels and not hold_reason(t) and would_start(t, office, s)


def order_key(t: Ticket) -> tuple[datetime, bool, int]:
    """The order tickets are added in: oldest first (by creation time), then `priority: high` before the rest among
    equals, then the lower number. A ticket with no creation time sorts last."""
    return (t.created_at or datetime.max.replace(tzinfo=timezone.utc), PRIORITY not in t.labels, t.number)


def stale(t: Ticket, now: datetime) -> bool:
    """Older than STALE_AFTER. Such a ticket is queued only with a design note (`has_design_note`)."""
    return t.created_at is not None and now - t.created_at > STALE_AFTER


def room(office: Office, s: Settings, room_hour: int = MAX_PER_HOUR) -> int:
    """How many to add: up to TARGET_READY ready, at most MAX_PER_RUN, and what is left of this hour's MAX_PER_HOUR."""
    return max(min(TARGET_READY - ready_count(office, s), MAX_PER_RUN, room_hour), 0)


def ranked(office: Office, s: Settings) -> list[Ticket]:
    return sorted((t for t in office.tickets if safe(t, office, s)), key=order_key)


def pick(office: Office, s: Settings, room_hour: int = MAX_PER_HOUR) -> list[Ticket]:
    """The first safe tickets in `order_key` order, as many as `room` allows. (Ticket age isn't judged here: see
    `choose`.)"""
    return ranked(office, s)[:room(office, s, room_hour)]


def has_design_note(comments: list[dict], s: Settings) -> bool:
    """A design note among the comments, from the owner, the bot or the office itself (anyone else's text doesn't
    count: it would let a stranger put an old ticket back in the queue)."""
    trusted = {s.owner, s.bot} | NOTE_AUTHORS
    return any((c.get("user") or {}).get("login") in trusted and _DESIGN_NOTE.search(c.get("body") or "")
               for c in comments)


def _clean(title: str) -> str:
    """One line of plain text, so a title can't write a false line into the log."""
    return "".join(c for c in " ".join(title.split()) if c.isprintable())[:TITLE_CHARS]


def _comment_text(ready: int, t: Ticket) -> str:
    where = f" in milestone {_clean(t.milestone)}" if t.milestone else ""
    return (f"### office\n\nThis ticket was {TOPPED_UP}: only {ready} tickets were waiting in the office queue "
            f"(it keeps {TARGET_READY} ready), and this one is{where} a milestone the office may queue.\n\n"
            f"To stop topping up, set the repo variable `{AUTO_QUEUE_VAR}` to `false`, or say \"ARVEX, stop "
            "topping up the queue\".")


def skipped_note(timelines: tuple[int, ...] | list[int], comments: list[int]) -> str:
    """The run's note on the tickets skipped because one of their reads failed."""
    notes = [f"{what} unreadable, skipped: {', '.join(f'#{n}' for n in numbers)}"
             for what, numbers in (("timeline", timelines), ("comments", comments)) if numbers]
    return "; ".join(notes)


def topup_text(problems: list[Any], recovered: list[str]) -> str:
    """The push. Only the guards speak: a top-up that worked is in the log, and isn't news."""
    lines = []
    for p in problems:
        if p.id == QUEUE_UNREADABLE:
            lines.append(f"The office queue top-up couldn't read Gitea {p.count} runs in a row, so nothing is queued.")
        else:
            lines.append(f"The office queue has been dry for 2 hours: {p.count} ready, a developer slot free, and no "
                         "safe ticket in the allowed milestones to add. To fix it, add the milestone that has "
                         "waiting tickets to OFFICE_MILESTONES (only you can).")
    if QUEUE_DRY in recovered:
        lines.append("Back to normal: the office queue has tickets again.")
    if QUEUE_UNREADABLE in recovered:
        lines.append("Back to normal: the office queue top-up reads Gitea again.")
    return " ".join(lines)
