"""Which parked needs-info tickets one sweep moves (#2373): its Gitea reads before anything changes.

Each pick's comments are read before it counts. One whose newest PM comment says there is "nothing left to build"
only waits for a live check: it is left alone (not re-queued, not sent to Dilshan) and the next parked ticket takes
its place, so it doesn't use up the run. One whose comments can't be read is skipped the same way, and named in the
run's note. A sweep comment on a pick counts as sent back once, even when the log lost its line. At most
READS_PER_MOVE comment lists are read for each move a run may make, so a pile of built tickets (they keep needs-info
and sort first) can't cost a read each, every hour, without limit (lesson 23).
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from arvex.watch.gitea import GiteaError
from arvex.watch.office_read import ReadOnlyGitea
from scripts.office.needs_info_sweep import Move, is_built, plan, was_swept
from scripts.office_manager import NEEDS_INFO, Ticket
from scripts.office_queue_topup_holds import hold_reason
from scripts.office_queue_topup_pick import NOTE_AUTHORS, Office, Settings, would_start

PAGE = 50
COMMENT_PAGES = 10  # 500 comments; a longer list counts as unreadable rather than judged on its oldest part
READS_PER_MOVE = 3  # comment lists read in one run: at most this many times `most`


@dataclass(frozen=True)
class Picks:
    moves: list[Move]
    built: list[Ticket]  # the PM called them built: they only wait for a live check
    unread: list[int]  # their comments couldn't be read, so they were left out
    capped: int = 0  # the comment-read cap, when the run reached it


def can_queue(t: Ticket, office: Office, s: Settings) -> bool:
    """The top-up's own rules, as if needs-info were already off: nothing holds it, and the manager would start it."""
    fresh = replace(t, labels=t.labels - {NEEDS_INFO})
    return not hold_reason(fresh) and would_start(fresh, office, s)


async def _comments(reader: ReadOnlyGitea, t: Ticket) -> list[dict] | None:
    """Every one of the ticket's comments, oldest first, or None when they can't all be read."""
    found: list[dict] = []
    for page in range(1, COMMENT_PAGES + 1):
        try:
            batch = await reader.get(f"/issues/{t.number}/comments", {"limit": PAGE, "page": page})
        except GiteaError:
            return None
        if not isinstance(batch, list):
            return None
        found += [c for c in batch if isinstance(c, dict)]
        if len(batch) != PAGE:  # a short page is the last; a longer one is the whole list from a Gitea without paging
            return found
    return None


async def picks(reader: ReadOnlyGitea, office: Office, s: Settings, *, ready: int, target: int, most: int,
                swept: set[int]) -> Picks:
    """This run's moves and the tickets left out on the way. Each ticket's comments are read at most once, and no
    more than READS_PER_MOVE * `most` lists in all; every round either reads a new pick or ends, so this stops. Every
    move returned has had its comments read."""
    trusted = {s.owner, s.bot} | NOTE_AUTHORS
    left_out: set[int] = set()
    built: list[Ticket] = []
    unread: list[int] = []
    checked: set[int] = set()
    cap = READS_PER_MOVE * most
    while True:
        moves = plan(office.tickets, ready=ready, on=True, pr_refs=office.pr_linked, swept=swept,
                     can_queue=lambda t: can_queue(t, office, s), target=target, most=most, built=left_out)
        new = [m.ticket for m in moves if m.ticket.number not in checked]
        if not new:
            return Picks(moves, built, unread)
        if len(checked) >= cap:  # only the picks already read may move
            return Picks([m for m in moves if m.ticket.number in checked], built, unread, cap)
        for t in new[:cap - len(checked)]:
            checked.add(t.number)
            comments = await _comments(reader, t)
            if comments is None:
                left_out.add(t.number)
                unread.append(t.number)
            elif is_built(comments, trusted):
                left_out.add(t.number)
                built.append(t)
            elif was_swept(comments, trusted):
                swept = swept | {t.number}
