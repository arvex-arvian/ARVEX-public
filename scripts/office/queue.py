"""Who queued or paused a ticket, from its events."""

from __future__ import annotations

from datetime import datetime, timedelta

import platform_safety  # (the platform-safety ceilings, which stay on under "no limits")

from .model import OFFICE_OPS, PAUSED, QUEUE, Ticket


def queue_counts(who: str, owner: str, milestone: str, *, bot: str, bot_milestones: set[str]) -> bool:
    """Whether an office-queue label added by `who` lets the office build the ticket: Dilshan's always does; the
    office bot's only on tickets in a milestone Dilshan listed in OFFICE_MILESTONES (off when empty,
    "let arvex-bot queue earning tickets", 29 Oct 2026), so nobody else can hand the office work."""
    return who == owner or (bool(bot) and who == bot and bool(milestone) and milestone in bot_milestones)


def queued_by(events: list[dict]) -> str:
    """Who last added office-queue, from the issue's events API JSON."""
    adds = [e for e in events if e.get("event") == "labeled" and (e.get("label") or {}).get("name") == QUEUE]
    return (adds[-1].get("actor") or {}).get("login", "") if adds else ""


def pause_expired(events: list[dict], *, owner: str, now: datetime, cooldown: timedelta) -> bool:
    """True when the issue's office-paused label was last added by the office itself (the COO),
    at least cooldown ago. A pause the owner added is never lifted automatically."""
    adds = [e for e in events if e.get("event") == "labeled" and (e.get("label") or {}).get("name") == PAUSED]
    if not adds:
        return False
    who = (adds[-1].get("actor") or {}).get("login", "")
    when = datetime.fromisoformat(adds[-1]["created_at"].replace("Z", "+00:00"))
    return who != owner and now - when >= cooldown


def usage_pause(t: Ticket) -> bool:
    """True when t's office-paused label can be a usage pause, the only kind the manager lifts by itself. The COO
    pauses on the Office ops issue. A pause on any other ticket is someone's decision, even when the bot wrote the
    label (#1366, two hours for a slow PC, was lifted early as a usage pause). The speed alarm waits for Dilshan."""
    return PAUSED in t.labels and OFFICE_OPS in t.labels and platform_safety.SPEED_ALARM not in t.labels


def person_lift(t: Ticket, events: list[dict], owner: str) -> datetime | None:
    """When a person's pause last came off t, from its events, or None. The Office ops issue only counts when the
    owner added the label: the office's own pauses there (usage, speed alarm) keep the check after a usage limit."""
    changes = [e for e in events if e.get("event") in ("labeled", "unlabeled")
               and (e.get("label") or {}).get("name") == PAUSED]
    if not changes or changes[-1]["event"] != "unlabeled":
        return None
    adds = [e for e in changes if e["event"] == "labeled"]
    added_by = (adds[-1].get("actor") or {}).get("login", "") if adds else ""
    if OFFICE_OPS in t.labels and added_by != owner:
        return None
    return datetime.fromisoformat(changes[-1]["created_at"].replace("Z", "+00:00"))
