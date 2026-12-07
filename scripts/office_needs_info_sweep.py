"""The needs-info sweep's Gitea calls (#2373): the thin caller of scripts/office/needs_info_sweep.py.

The hourly queue top-up (scripts/office_queue_topup.py) calls `sweep` once it has read the office and found it not
paused. While fewer than the ready target are ready (`OFFICE_NEEDS_INFO_READY_TARGET`, 40), up to
`OFFICE_NEEDS_INFO_SWEEP_MAX` (10) parked `needs-info` tickets go back to the queue (`office-queue` on, `needs-info`
off, one `### office` comment), never more than the target is short by; one the sweep sent back once already goes to
`waiting-on-dilshan` instead (`office-queue` and `needs-info` off). Each is written to data/office_needs_info_sweep.log
before its labels change, and each run ends with a "ready N of T" line for the voice answer. Each pick's comments are
read first: one whose newest PM comment says "nothing left to build" keeps `needs-info`, gets one `BUILT` log line a
day (this PC's day, the one the voice answer reads), is named in the run's note, and the next parked ticket takes its
place. One whose comments can't be read is left out and named in the note too.

The labels go on before `needs-info` comes off, so a ticket is held by a label at every step. The sweep never stops
the top-up: any failure ends the sweep only, and is named in the run's note (lesson 16).
"""

from __future__ import annotations

import os
from datetime import datetime, tzinfo
from pathlib import Path

from arvex.watch.gitea import GiteaError
from arvex.watch.needs_info_log import (
    BUILT,
    FAILED,
    LOG_FILE,
    REQUEUED,
    WAITING,
    built_on,
    log_line,
    ready_line,
    swept_numbers,
)
from arvex.watch.office_read import GiteaLike, ReadOnlyGitea
from arvex.watch.office_state import _iso
from scripts.office.needs_info_sweep import (
    MAX_PER_RUN,
    MAX_VAR,
    MOST_PER_RUN,
    MOST_READY_TARGET,
    READY_TARGET,
    SWITCH,
    TARGET_VAR,
    Move,
    comment_text,
    parked,
    setting,
    switched_on,
)
from scripts.office_manager import NEEDS_INFO, QUEUE, Ticket
from scripts.office_needs_info_picks import PAGE, can_queue, picks
from scripts.office_queue_topup_pick import Office, Settings, Unreadable
from scripts.office_queue_topup_read import _logged, _variable, ticket_from_gitea

__all__ = ["LOG_FILE", "sweep"]
LABEL_PAGES = 10
LOCAL: tzinfo | None = None  # the day a BUILT line counts once in: None is this PC's own time zone (tests set one)


def _read_log(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    except OSError:
        raise Unreadable("its log can't be read") from None


async def _label_ids(reader: ReadOnlyGitea) -> dict[str, int]:
    """Every label's id by name. Raises GiteaError or Unreadable."""
    ids: dict[str, int] = {}
    for page in range(1, LABEL_PAGES + 1):
        batch = await reader.get("/labels", {"limit": PAGE, "page": page})
        if not isinstance(batch, list):
            raise Unreadable("/labels came back in an odd shape")
        ids |= {lb["name"]: lb["id"] for lb in batch if isinstance(lb, dict) and isinstance(lb.get("id"), int)}
        if len(batch) < PAGE:
            return ids
    raise Unreadable(f"/labels is longer than {LABEL_PAGES} pages")


async def _fresh(reader: ReadOnlyGitea, t: Ticket, office: Office) -> Ticket | None:
    """The ticket read again just before its labels change, or None if it isn't parked any more (or can't be read)."""
    try:
        item = await reader.get(f"/issues/{t.number}")
    except GiteaError:
        return None
    fresh = ticket_from_gitea(item) if isinstance(item, dict) and item.get("state") == "open" else None
    return fresh if fresh is not None and parked(fresh, office.pr_linked) else None


async def _move(gitea: GiteaLike, t: Ticket, move: Move, ids: dict[str, int], ready: int, target: int) -> None:
    """Raises GiteaError. Adds first, then takes off: a held label stays on at every step."""
    await gitea.call("POST", f"/issues/{t.number}/labels", body={"labels": [ids[move.adds]]})
    if move.to_dilshan and QUEUE in t.labels:
        await gitea.call("DELETE", f"/issues/{t.number}/labels/{ids[QUEUE]}")
    await gitea.call("DELETE", f"/issues/{t.number}/labels/{ids[NEEDS_INFO]}")
    try:  # a lost comment loses only the note; the log still knows the ticket was sent back
        await gitea.call("POST", f"/issues/{t.number}/comments", body={"body": comment_text(move, ready, target)})
    except GiteaError:
        pass


async def sweep(gitea: GiteaLike, reader: ReadOnlyGitea, office: Office, s: Settings, ready: int, now: datetime,
                log_path: Path, dry_run: bool = False) -> str:
    """One sweep. Returns its part of the run's note ("" when it had nothing to do). Never raises GiteaError or
    Unreadable. A dry run reads only."""
    try:
        on = switched_on(await _variable(reader, SWITCH), os.environ.get(SWITCH, ""))
        if not on:
            return ""
        target, most, bad = await _limits(reader)
        text = _read_log(log_path)
        found = await picks(reader, office, s, ready=ready, target=target, most=most, swept=swept_numbers(text))
        moves, left = found.moves, _left_out(found.built, found.unread, found.capped)
        if dry_run:
            listed = ", ".join(f"#{m.ticket.number}" for m in moves)
            return _notes(f"needs-info sweep would move: {listed}" if moves else "", left, bad)
        here = now.astimezone(LOCAL)  # the voice answer counts this PC's day, so the once-a-day line does too
        logged = set(built_on(text, here.date(), here.tzinfo))
        for t in found.built:  # once a day each, for "how many wait for a live check?"; lost: only that answer
            if t.number not in logged:
                _logged(log_path, log_line(_iso(now), BUILT, t.number, t.title))
        note = await _apply(gitea, reader, office, s, moves, ready, target, now, log_path) if moves else ""
        _logged(log_path, ready_line(_iso(now), ready, target))  # "N ready of target T" by voice; lost: only that
        return _notes(note, left, bad)
    except Unreadable as exc:
        return f"needs-info sweep: unreadable ({exc})"
    except GiteaError as exc:
        return f"needs-info sweep: unreadable ({exc.status})"


async def _limits(reader: ReadOnlyGitea) -> tuple[int, int, str]:
    """(ready target, most moved in one run, note): each from its repo variable, else the .env, else the default. A
    bad value (not a number, below 1, above its cap) falls back to its default, and the note says so in one line."""
    found: list[int] = []
    bad: list[str] = []
    for name, default, most in ((TARGET_VAR, READY_TARGET, MOST_READY_TARGET), (MAX_VAR, MAX_PER_RUN, MOST_PER_RUN)):
        value, ok = setting(await _variable(reader, name), os.environ.get(name, ""), default=default, most=most)
        found.append(value)
        if not ok:
            bad.append(f"{name} isn't a whole number from 1 to {most}, so {default} is used")
    return found[0], found[1], ("needs-info sweep: " + "; ".join(bad)) if bad else ""


async def _apply(gitea: GiteaLike, reader: ReadOnlyGitea, office: Office, s: Settings, moves: list[Move], ready: int,
                 target: int, now: datetime, log_path: Path) -> str:
    """Makes the planned moves, each checked again first. Raises GiteaError or Unreadable."""
    ids = await _label_ids(reader)
    done: list[str] = []
    for planned in moves:
        t = await _fresh(reader, planned.ticket, office)
        if t is None or not (planned.to_dilshan or can_queue(t, office, s)):  # held since the list was read
            continue
        move = Move(t, planned.to_dilshan)
        if move.adds not in ids or NEEDS_INFO not in ids or (move.to_dilshan and QUEUE not in ids):
            return _note(done, f"no {move.adds} label")
        kind = WAITING if move.to_dilshan else REQUEUED
        if not _logged(log_path, log_line(_iso(now), kind, t.number, t.title)):
            return _note(done, "its log can't be written")
        try:
            await _move(gitea, t, move, ids, ready, target)
        except GiteaError as exc:
            _logged(log_path, log_line(_iso(now), FAILED, t.number, f"(HTTP {exc.status})"))
            return _note(done, f"a label change failed ({exc.status})")
        done.append(f"#{t.number}{' to Dilshan' if move.to_dilshan else ''}")
    return _note(done, "")


def _left_out(built: list[Ticket], unread: list[int], capped: int) -> str:
    """The note's line for the tickets read but left alone, and for a run that hit its comment-read cap."""
    parts = [f"built, waiting for a live check: {', '.join(f'#{t.number}' for t in built)}" if built else "",
             f"comments unreadable: {', '.join(f'#{n}' for n in unread)}" if unread else "",
             f"stopped after reading {capped} tickets' comments" if capped else ""]
    return ("needs-info sweep: " + "; ".join(p for p in parts if p)) if any(parts) else ""


def _notes(*parts: str) -> str:
    return "; ".join(p for p in parts if p)


def _note(done: list[str], problem: str) -> str:
    moved = f"needs-info sweep moved: {', '.join(done) or 'none'}"
    return f"{moved} ({problem})" if problem else moved
