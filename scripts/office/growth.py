"""The growth hand-over: which built Earning tickets get a growth role."""

from __future__ import annotations

from datetime import datetime, timedelta

from .eligibility import is_bug
from .model import _GROWTH_RULES, EARNING, GROWTH_LABELS, GROWTH_RECENT, KIT_BUILT, Ticket


def growth_role(t: Ticket) -> str:
    """The growth role that follows up a built Earning ticket: listings go to SEO, outreach to proposals, videos to
    the content creator, pricing to finance, anything else to the marketing manager."""
    for text in (t.title, t.body):
        for pattern, role in _GROWTH_RULES:
            if pattern.search(text):
                return role
    return "marketing-manager"


def growth_handover(tickets: list[Ticket], merged: set[int], bot_milestones: set[str], slots: int,
                    now: datetime | None = None,
                    recent: timedelta = GROWTH_RECENT) -> tuple[list[tuple[Ticket, str]], list[Ticket]]:
    """Which built Earning tickets get a growth role now, and which wait for a later run. Pure, so it can be tested
    without the code host. A ticket qualifies when it is in a milestone Dilshan listed for the queue bot, is an
    earning product (the earning label; the milestone also holds HQ and office tickets) and not a bug, a merged PR
    closes it (or it has the kit-built label), and no growth role was handed it yet. A closed ticket counts only
    when a merged PR closes it and it closed within `recent` of now (it is labelled, never reopened). At most
    `slots` go per run, oldest first; 0 or an empty milestone list turns the hand-over off."""
    def built(t: Ticket) -> bool:
        if t.closed_at is None:
            return t.number in merged or KIT_BUILT in t.labels
        return t.number in merged and now is not None and now - t.closed_at <= recent

    ready = sorted((t for t in tickets if t.milestone and t.milestone in bot_milestones
                    and (EARNING in t.labels or KIT_BUILT in t.labels) and not is_bug(t)
                    and built(t) and not t.labels & GROWTH_LABELS),
                   key=lambda t: t.number)
    take = ready[:max(slots, 0)]
    return [(t, growth_role(t)) for t in take], ready[len(take):]


def growth_slots(raw: str | None) -> int:
    """Hand-overs per run from OFFICE_GROWTH_SLOTS: empty or a typo is 3."""
    try:
        return int(raw) if raw and raw.strip() else 3
    except ValueError:
        return 3
