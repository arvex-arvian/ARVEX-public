"""Blocks of make_plan moved out of plan.py (#1777): stuck tickets, the runner queue and the usage pause."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta

from .model import IN_PROGRESS, PAUSED, Ticket
from .runs import breaker_tripped


def find_stuck(open_issues: list[Ticket], running: set[int], now: datetime, stuck_after: timedelta) -> list[Ticket]:
    """Tickets marked in progress with no office run behind them for longer than stuck_after."""
    # A ticket marked in progress with no office run behind it lost its run (cancelled,
    # crashed, runner died). Give its slot back and treat it as failed.
    return [
        t
        for t in open_issues
        if IN_PROGRESS in t.labels
        and t.number not in running
        and t.updated_at is not None
        and now - t.updated_at > stuck_after
    ]


def runner_queue_limit(waiting_for_runner: Sequence[str], max_waiting_runs: int, free: int, notes: list[str]) -> int:
    """Hold new tickets while office runs wait for a runner; returns the new free count and adds a note."""
    # A short queue is normal on a busy day, so tickets keep starting until it reaches the limit (#1383); a run
    # started now only queues behind the others, and each start counts, so one plan can't overshoot the limit.
    # The oldest queued run is named so a queue that never moves (no runner online) is easy to spot.
    count = len(waiting_for_runner)
    oldest = f" (oldest: {waiting_for_runner[0]})" if waiting_for_runner[0] else ""
    waits = f"{count} office {'run waits' if count == 1 else 'runs wait'} for a runner{oldest}"
    if max_waiting_runs <= 0:  # 0 turns the limit off
        notes.append(f"{waits}; no limit is set, so new tickets still start.")
    elif count >= max_waiting_runs:
        free = 0
        notes.append(f"{waits}; not starting more (limit {max_waiting_runs}).")
    else:
        free = min(free, max_waiting_runs - count)
        notes.append(f"{waits}; new tickets still start (limit {max_waiting_runs}).")
    return free


def usage_hold(
    open_issues: list[Ticket],
    *,
    recent_results: list[str] | None,
    last_failure_at: datetime | None,
    now: datetime,
    cooldown: timedelta,
    over_budget: str,
    probe: bool,
    free: int,
    notes: list[str],
) -> tuple[bool, bool, int]:
    """The pause switch, the failure breaker and the budget; returns (paused, probe, free) and adds notes."""
    # Usage safety: an "office-paused" label on any open issue (the COO's switch) stops
    # new work, and so do repeated failures, which usually mean Claude usage ran out,
    # a rate limit, or a broken token. Running work is never cancelled.
    paused = bool(over_budget)
    if any(PAUSED in t.labels for t in open_issues):
        paused = True
        free = 0
        notes.append("Paused: an issue has the office-paused label. Remove it to resume.")
    if breaker_tripped(recent_results or []):
        # Claude usage resets every few hours, so after the cooldown try one ticket again.
        # If it fails too, the pause starts over.
        if last_failure_at is not None and now - last_failure_at >= cooldown:
            probe = True
        else:
            paused = True
            free = 0
            notes.append("Paused: 3 of the last 4 office runs failed (usage limit, rate limit or token?). "
                         f"It tries again on its own {cooldown.total_seconds() / 3600:g} hours after the last failure.")
    if over_budget:
        free = 0
        notes.append(over_budget)
    return paused, probe, free
