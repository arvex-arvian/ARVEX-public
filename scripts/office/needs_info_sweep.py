"""Parked needs-info tickets back to the product manager (#2373): which ones, in what order, and the comments.

When the PM returns go=false, office.yml's wrap-up puts `needs-info` on the ticket, and nothing ever took it off. So
tickets that only lacked details the office could write itself piled up: 97 of them on 4 Dec, with 10 ready. Now each
hourly queue top-up, while fewer than the ready target (READY_TARGET, 40 unless set) are ready, sends up to
MAX_PER_RUN (10 unless set) of them back through the PM for a re-spec (`priority: high` first, then oldest), and never
more than the target is short by. A ticket the sweep already sent back once that comes back
`needs-info` again has a real question for Dilshan: it goes to `waiting-on-dilshan` instead, so nothing loops. One the
PM already called built ("nothing left to build": it only waits for a live check) is left alone: not re-queued, not
sent to Dilshan, and it takes no place in the run.

Pure: nothing here reads or writes Gitea. scripts/office_needs_info_sweep.py is the thin caller.
"""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import datetime, timezone

from .model import NEEDS_INFO, PRIORITY, QUEUE, Ticket

MAX_PER_RUN = 10  # OFFICE_NEEDS_INFO_SWEEP_MAX unless set: about 100 parked tickets cleared in a working day
READY_TARGET = 40  # OFFICE_NEEDS_INFO_READY_TARGET unless set: the sweep runs while fewer than this are ready
# The highest each setting takes. Above it is a typo (100 for 10 would send every parked ticket to a paid PM run in one
# hour), so it falls back like any bad value. 500 is the voice command's own cap (MAX_READY_TARGET).
MOST_PER_RUN, MOST_READY_TARGET = 25, 500
SWITCH = "OFFICE_NEEDS_INFO_SWEEP"  # repo variable, or the alarm PC's .env: only the text "false" turns it off
TARGET_VAR, MAX_VAR = "OFFICE_NEEDS_INFO_READY_TARGET", "OFFICE_NEEDS_INFO_SWEEP_MAX"  # repo variable, then the .env
WAITING_ON_DILSHAN = "waiting-on-dilshan"
# Never swept: a plan, or a ticket that waits on something else. An open PR on it is checked by the caller's list.
SKIP_LABELS = frozenset({"epic", "blocked", WAITING_ON_DILSHAN, "on-hold"})
MARK = "back for a PM re-spec"  # in every sweep comment: how a later run knows the ticket was sent back once
BUILT_MARK = "nothing left to build"  # in the PM's newest comment: built, only a live check is left (any case)
PM_HEADING = "### product-manager"


@dataclass(frozen=True)
class Move:
    ticket: Ticket
    to_dilshan: bool  # True: re-specced once already, so waiting-on-dilshan; False: back to the queue

    @property
    def adds(self) -> str:
        return WAITING_ON_DILSHAN if self.to_dilshan else QUEUE


def switched_on(*values: str) -> bool:
    """Off when any of the places it can be set says "false"; unset or anything else leaves it on."""
    return all(v.strip().lower() != "false" for v in values)


def setting(*values: str, default: int, most: int) -> tuple[int, bool]:
    """The first value that isn't blank, as a whole number from 1 to `most`: (number, True). All blank: (default,
    True). Anything else (not a number, below 1, above `most`): (default, False), so the run can say it was bad."""
    text = next((v.strip() for v in values if v.strip()), "")
    if not text:
        return default, True
    if text.isdecimal() and 1 <= int(text) <= most:
        return int(text), True
    return default, False


def order_key(t: Ticket) -> tuple[bool, datetime, int]:
    """`priority: high` first, then the oldest, then the lower number. No creation time sorts last."""
    return (PRIORITY not in t.labels, t.created_at or datetime.max.replace(tzinfo=timezone.utc), t.number)


def parked(t: Ticket, pr_refs: Collection[int]) -> bool:
    """A needs-info ticket the sweep may look at at all."""
    return (NEEDS_INFO in t.labels and not t.labels & SKIP_LABELS and not t.title.lower().startswith("epic")
            and t.number not in pr_refs)


def plan(tickets: Collection[Ticket], *, ready: int, on: bool, pr_refs: Collection[int], swept: Collection[int],
         can_queue: Callable[[Ticket], bool], target: int = READY_TARGET, most: int = MAX_PER_RUN,
         built: Collection[int] = ()) -> list[Move]:
    """This run's moves: `most` at most, and never more than `target - ready`, so one run doesn't overshoot. Nothing
    while the switch is off or `target` or more are ready. `swept`: tickets sent back once before (the log).
    `built`: tickets to leave alone (the PM called them built, or their comments can't be read): they take no place.
    `can_queue`: whether the manager would start the ticket once needs-info is off, and nothing says it must never be
    queued by a script (the top-up's own rules)."""
    limit = min(most, target - ready)
    if not on or limit <= 0:
        return []
    moves: list[Move] = []
    for t in sorted((t for t in tickets if parked(t, pr_refs) and t.number not in built), key=order_key):
        if t.number in swept:
            moves.append(Move(t, True))
        elif can_queue(t):
            moves.append(Move(t, False))
        if len(moves) >= limit:
            break
    return moves


def was_swept(comments: list[dict], trusted: Collection[str]) -> bool:
    """A sweep comment from the office itself is on the ticket (anyone else's copy of the words doesn't count)."""
    return any((c.get("user") or {}).get("login") in trusted and (c.get("body") or "").startswith("### office")
               and MARK in (c.get("body") or "") for c in comments)


def is_built(comments: list[dict], trusted: Collection[str]) -> bool:
    """The newest `### product-manager` comment from the office itself says there is nothing left to build. An older
    one doesn't count (a later re-spec may have found more), nor anyone else's copy of the words."""
    pm = [c for c in comments if (c.get("user") or {}).get("login") in trusted
          and (c.get("body") or "").lstrip().startswith(PM_HEADING)]
    return bool(pm) and BUILT_MARK in (pm[-1].get("body") or "").lower()


def comment_text(move: Move, ready: int, target: int = READY_TARGET) -> str:
    if move.to_dilshan:
        return ("### office\n\nThe product manager still had a question after this ticket's re-spec, so it now waits "
                f"on Dilshan (`{WAITING_ON_DILSHAN}`) instead of `{NEEDS_INFO}`; the question is in the PM's comment "
                f"above. It was sent {MARK} once already, so the needs-info sweep won't send it round again (#2373).")
    return (f"### office\n\nThis ticket had `{NEEDS_INFO}` and is {MARK}: only {ready} tickets were ready "
            f"(the office aims for {target}). Product manager: fill in the missing details yourself (acceptance "
            "steps, files, size). Only a real owner decision (money, looks, accounts) goes to Dilshan, as one short "
            f"question; that ticket then waits on him (`{WAITING_ON_DILSHAN}`).\n\nTo stop this, set the repo "
            f"variable `{SWITCH}` to `false`, or say \"ARVEX, stop clearing needs-info\".")
