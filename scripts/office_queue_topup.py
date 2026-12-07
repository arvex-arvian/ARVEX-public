"""Office queue top-up (#1300): keeps ten tickets ready, so the office doesn't run dry while tickets wait.

A plain script, no Claude. The office alarm (scripts/office_alarm.py) calls it once an hour. It adds office-queue to
the oldest safe tickets (see `order_key`), at most MAX_PER_RUN a run and MAX_PER_HOUR in any hour (counted from the
log), and writes each number and title to a log. Each added ticket gets one comment saying why (#1586). The repo
variable OFFICE_AUTO_QUEUE=false switches it off.

Queueing a ticket spends plan usage and can't be taken back once a developer starts, so everything here fails closed.
One hand top-up queued old tickets without reading them (#5, #6, #12, #13, #14), and #14 started before it could be
stopped. A ticket is added only if BOTH of these hold:

- `hold_reason` finds nothing: it reads the labels, the title and the text for what must never be queued on its own.
- the office manager's own `eligible()` would start it, once the bot's label counts (`queue_counts`). So a ticket
  outside OFFICE_MILESTONES (the one list the manager reads too, #1593), with an open dependency or with an open PR
  is never queued.

Any read that fails or comes back cut short stops the whole run, with nothing added: a list of open PRs that lost its
last page would make a ticket with a PR look free. Each ticket is read once more just before its label goes on. Only
a queued ticket's timeline and an old ticket's comments fail alone: that ticket is skipped and named in the note.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from arvex.watch.gitea import GiteaError
from arvex.watch.office_read import PAUSED_LABEL, GiteaLike, ReadOnlyGitea
from arvex.watch.office_state import _iso
from scripts.office_manager import HOLD_LABELS, QUEUE, Ticket, linked_issues, queue_counts, queued_by
from scripts.office_needs_info_sweep import LOG_FILE as SWEEP_LOG
from scripts.office_needs_info_sweep import sweep

# Moved out in #1773 and re-exported here: what is never queued to office_queue_topup_holds.py, the settings, order
# and texts to office_queue_topup_pick.py, and the readers to office_queue_topup_read.py (the log writer too, #1725).
# isort: off
from scripts.office_queue_topup_holds import (  # noqa: F401
    _NOT_A_BUILD, _OFFICE_OWN, _OFFICE_TITLE, _OWNER_LOCK, _PERSON_NEEDED, _REBUILT, NEVER_QUEUE, TOPUP_HOLD_LABELS,
    hold_reason)
from scripts.office_queue_topup_pick import (  # noqa: F401
    _DESIGN_NOTE, AUTO_QUEUE_VAR, DRY_AFTER, DRY_BELOW, HOUR, LOG_FILE, MAX_PER_HOUR, MAX_PER_RUN, NOTE_AUTHORS,
    PRIORITY, QUEUE_DRY, STALE_AFTER, TARGET_READY, TITLE_CHARS, TOPPED_UP, TOPUP_IDS, Office, Result, Settings,
    Unreadable, _clean, _comment_text, _starts, free_slots, has_design_note, order_key, pick, ranked, ready_count,
    room, safe, skipped_note, stale, topup_text, would_start)
from scripts.office_queue_topup_read import (  # noqa: F401
    _PART_OF, LOG_CAP, _created, _labels, _logged, _names, _pr_refs, _still_safe, _variable, added_in_the_last_hour,
    events_from_timeline, read_settings, ticket_from_gitea, write_log)
# isort: on

MAX_STALE_READS = 20  # comment lists read per run to look for a design note
PAGE = 50
MAX_PAGES = 20  # 1000 of anything: past it the list is cut short, and the run stops
MERGED_PAGES = 2  # the newest 100 closed PRs, as far back as the manager looks


async def choose(reader: ReadOnlyGitea, office: Office, s: Settings, now: datetime,
                 limit: int) -> tuple[list[Ticket], list[int]]:
    """The tickets to add, in `order_key` order, `limit` at most, and the old tickets whose comments couldn't be read.
    One older than STALE_AFTER is skipped unless its comments hold a design note; at most MAX_STALE_READS such comment
    lists are read in a run. A failed comment read skips only that ticket (lesson 16): skipping queues nothing."""
    chosen: list[Ticket] = []
    unread: list[int] = []
    reads = 0
    for t in ranked(office, s):
        if len(chosen) >= limit:
            break
        if stale(t, now):
            if reads >= MAX_STALE_READS:
                continue
            reads += 1
            try:
                comments = await _pages(reader, f"/issues/{t.number}/comments", {})
            except Unreadable:
                unread.append(t.number)
                continue
            if not has_design_note(comments, s):
                continue
        chosen.append(t)
    return chosen, unread


async def _pages(reader: ReadOnlyGitea, path: str, params: dict[str, Any], newest: int = 0) -> list[dict]:
    """Every page of a list, or with `newest` only that many pages. Raises Unreadable on an error, an odd answer, or
    a whole list longer than MAX_PAGES."""
    found: list[dict] = []
    for page in range(1, (newest or MAX_PAGES) + 1):
        try:
            batch = await reader.get(path, {**params, "limit": PAGE, "page": page})
        except GiteaError as exc:
            raise Unreadable(f"{path} failed ({exc.status})") from None
        if not isinstance(batch, list) or not all(isinstance(i, dict) for i in batch):
            raise Unreadable(f"{path} came back in an odd shape")
        found += batch
        if len(batch) < PAGE:
            return found
    if newest:
        return found
    raise Unreadable(f"{path} is longer than {MAX_PAGES} pages")


async def read_office(reader: ReadOnlyGitea, s: Settings) -> Office:
    """The open tickets and PRs. Raises Unreadable, except for a queued ticket's timeline: that ticket's label then
    doesn't count, and it is listed in `unread_timelines` (#1725). A ticket a merged PR closes is left out."""
    issues = await _pages(reader, "/issues", {"state": "open", "type": "issues"})
    prs = await _pages(reader, "/pulls", {"state": "open"})
    closed = await _pages(reader, "/pulls", {"state": "closed", "sort": "recentupdate"}, newest=MERGED_PAGES)
    done = linked_issues([p.get("body") or "" for p in closed if p.get("merged_at") or p.get("merged")])
    tickets = [t for i in issues if (t := ticket_from_gitea(i)) is not None and t.number not in done]
    # Who queued it decides whether the label counts, and only a ticket that isn't held can be started at all.
    unread: list[int] = []
    for t in tickets:
        if QUEUE in t.labels and t.author != s.owner and not t.labels & HOLD_LABELS:
            try:  # one bad timeline skips only its ticket: never counted as queued on a guess (lesson 24)
                who = queued_by(events_from_timeline(await _pages(reader, f"/issues/{t.number}/timeline", {})))
            except Unreadable:
                unread.append(t.number)
                continue
            t.queued_by_owner = queue_counts(who, s.owner, t.milestone, bot=s.bot,
                                             bot_milestones=set(s.bot_milestones))
    return Office(tuple(tickets), frozenset(p["number"] for p in prs if isinstance(p.get("number"), int)),
                  frozenset(_pr_refs(prs)), tuple(unread))


async def _label_id(reader: ReadOnlyGitea) -> int:
    for label in await _pages(reader, "/labels", {}):
        if label.get("name") == QUEUE and isinstance(label.get("id"), int):
            return label["id"]
    raise Unreadable(f"no {QUEUE} label")


async def _comment_once(gitea: GiteaLike, reader: ReadOnlyGitea, t: Ticket, ready: int) -> None:
    """One comment saying why it was queued, unless one is already there. A failure here only loses the comment: the
    label and its log line stand."""
    try:
        have = await _pages(reader, f"/issues/{t.number}/comments", {})
        if any((c.get("body") or "").startswith("### office") and TOPPED_UP in (c.get("body") or "") for c in have):
            return
        await gitea.call("POST", f"/issues/{t.number}/comments", body={"body": _comment_text(ready, t)})
    except (GiteaError, Unreadable):
        pass


async def _add(gitea: GiteaLike, reader: ReadOnlyGitea, picked: list[Ticket], office: Office, s: Settings,
               log_path: Path, now: datetime, ready: int) -> tuple[list[int], str]:
    """Queue the picked tickets and log each. Stops at the first failure: the next would most likely fail the same
    way (a token that can't write), and a label with no log line is what the log exists to rule out."""
    label = await _label_id(reader)
    added: list[int] = []
    for t in picked:
        if not await _still_safe(reader, t, office, s):
            continue
        if not _logged(log_path, f"{_iso(now)} queuing #{t.number} {_clean(t.title)}"):
            return added, "the log can't be written"
        try:
            await gitea.call("POST", f"/issues/{t.number}/labels", body={"labels": [label]})
        except GiteaError as exc:
            _logged(log_path, f"{_iso(now)} FAILED #{t.number} (HTTP {exc.status})")
            return added, f"adding a label failed ({exc.status})"
        added.append(t.number)
        await _comment_once(gitea, reader, t, ready)
    return added, ""


async def top_up(gitea: GiteaLike, now: datetime, log_path: Path, dry_run: bool = False) -> Result:
    """One run. Never raises GiteaError. Only the label POST and one comment per added ticket write to Gitea; a dry
    run never reaches them."""
    reader = ReadOnlyGitea(gitea)
    try:
        s = await read_settings(reader)
        if not s.auto_queue:
            return Result(None, note=f"off ({AUTO_QUEUE_VAR} is false)")
        if not s.on:
            return Result(None, note="off (autopilot, or no milestone the bot may queue)")
        office = await read_office(reader, s)
        if any(PAUSED_LABEL in t.labels for t in office.tickets):
            return Result(None, note="office paused")
        ready = ready_count(office, s)  # parked needs-info tickets back to the PM first (#2373); never raises
        swept = await sweep(gitea, reader, office, s, ready, now, log_path.with_name(SWEEP_LOG), dry_run)
        left = MAX_PER_HOUR - added_in_the_last_hour(log_path, now)
        if left <= 0:
            return Result(None, note=_notes(f"hourly cap of {MAX_PER_HOUR} reached", swept))
        free = free_slots(office, s)
        picked, unread = await choose(reader, office, s, now, room(office, s, left))
        skipped = skipped_note(office.unread_timelines, unread)
        if dry_run:
            return Result(ready, free, planned=tuple(t.number for t in picked), note=_notes(skipped, swept))
        added, note = await _add(gitea, reader, picked, office, s, log_path, now, ready)
    except Unreadable as exc:
        return Result(None, note=f"unreadable: {exc}")
    return Result(ready, free, tuple(added), note=_notes(note, skipped, swept))


def _notes(*parts: str) -> str:
    return "; ".join(p for p in parts if p)
