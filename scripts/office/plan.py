"""make_plan: which tickets start now."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta

import usage_scope

from .clash_wait import ticket_files
from .eligibility import eligible, is_bug
from .model import (
    DEFAULT_MAX_WAITING_RUNS,
    FAILED,
    IN_PROGRESS,
    IN_REVIEW,
    PRIORITY,
    Plan,
    Ticket,
)
from .plan_limits import find_stuck, runner_queue_limit, usage_hold
from .release import RELEASE_HOLDS


def make_plan(
    open_issues: list[Ticket],
    *,
    owner: str,
    open_prs: set[int],
    pr_linked: set[int],
    running: set[int],
    slots: int,
    max_open: int,
    runs_today: int,
    daily_cap: int,
    milestones: set[str] | None,
    now: datetime,
    recent_results: list[str] | None = None,
    last_failure_at: datetime | None = None,
    probe: bool = False,
    cooldown: timedelta = timedelta(hours=5),
    over_budget: str = "",
    stuck_after: timedelta = timedelta(minutes=30),
    build_ideas: bool = False,
    build_role_tickets: bool = False,
    max_open_prs: int = 6,
    build_role_bugs: bool = False,
    bug_slots: int = 0,
    dev_prs: set[int] | None = None,
    max_total_prs: int = 0,
    merged_24h: int = 0,
    max_merged_24h: int = 0,
    waiting_for_runner: Sequence[str] = (),
    max_waiting_runs: int = DEFAULT_MAX_WAITING_RUNS,
    essential_only: bool = False,
    waits: dict[int, str] | None = None,
    looping: set[int] | None = None,
) -> Plan:
    """Decide which tickets to start. Pure, so it can be tested without GitHub.

    recent_results are the conclusions of the latest finished office runs, newest first, and
    last_failure_at is when the newest failed one ended. probe means a usage pause just ended,
    so only one ticket starts, to check Claude works again. waiting_for_runner holds the office runs
    no runner has picked up; new tickets hold at max_waiting_runs (0 is no limit). over_budget, from budget_note(),
    says why Claude spend is too close to the plan's limit to start anything. max_open_prs is
    the merge-first cap: PRs waiting on a developer (dev_prs: changes requested or a merge
    conflict; every open PR when not given) plus tickets in progress stay under it. A PR that only
    waits for reviewers or the merge doesn't hold a developer back. max_total_prs caps every open
    PR plus tickets in progress, so the pile can't grow without end (0 = no limit).
    merged_24h is how many PRs merged in the last 24 hours; at max_merged_24h (a platform-safety limit)
    no new ticket starts, so the office keeps a calm pace (0 = no limit, only in tests).
    bug_slots of the slots are kept for bug tickets (the bug-fix engineer) and the rest for
    everything else; a kind with nothing ready lends its slots to the other.
    waits, from clash_waits(), holds ready tickets back a round with the line that says why.
    """
    notes: list[str] = []
    open_numbers = {t.number for t in open_issues} | open_prs

    stuck = find_stuck(open_issues, running, now, stuck_after)
    stuck_numbers = {t.number for t in stuck}
    busy = [t for t in open_issues if IN_PROGRESS in t.labels and t.number not in stuck_numbers]
    # A ticket in review whose PR was closed without merging holds no slot; the COO follows it up.
    in_review = [t for t in open_issues if IN_REVIEW in t.labels and t.number in pr_linked]
    # Released tickets lost in-review already; looping ones are on the health page and held ones wait on purpose.
    orphaned = [t for t in open_issues if IN_REVIEW in t.labels and t.number not in pr_linked
                and t.number not in (looping or set()) and not t.labels & RELEASE_HOLDS]
    notes += [f"#{t.number} is in-review but has no open PR; released after the grace hour." for t in orphaned]
    busy_areas = {t.lock for t in busy}
    # A developer slot is held only while the developer builds. Once the ticket's PR is open, the
    # review desk has it, so the slot goes to the next ticket (#624); the area stays busy.
    building = [t for t in busy if t.number not in pr_linked]  # a PR on its way

    free = slots - len(building)
    # 0 turns these caps off (Dilshan, 28 Oct: no limits unless he asks for one).
    if max_open > 0:
        free = min(free, max_open - len(busy) - len(in_review))
        if len(busy) + len(in_review) >= max_open:
            notes.append(f"{len(in_review)} tickets wait for review or merge; merge some to free slots.")
    if daily_cap > 0:
        free = min(free, daily_cap - runs_today)
    # Merge first (Dilshan's rule): many open PRs at once keep conflicting with each other,
    # so new tickets wait until the open ones are fixed and merged.
    # Only PRs a developer has to work on count: reviews run in parallel with new tickets (#624).
    waiting = open_prs if dev_prs is None else dev_prs & open_prs
    if max_open_prs > 0:  # 0 turns the cap off
        free = min(free, max_open_prs - len(waiting) - len(building))
    if max_total_prs > 0:
        free = min(free, max_total_prs - len(open_prs) - len(building))
    merge_first = (0 < max_open_prs <= len(waiting) + len(building)
                   or 0 < max_total_prs <= len(open_prs) + len(building))
    if merge_first:
        notes.append(f"Merge first: {len(waiting)} PRs wait on a developer, {len(open_prs)} open in all, "
                     f"{len(building)} tickets in progress (limits {max_open_prs} and {max_total_prs or 'none'}). "
                     "New tickets wait until some PRs are fixed or merged.")
    if waiting_for_runner:
        free = runner_queue_limit(waiting_for_runner, max_waiting_runs, free, notes)
    if 0 < max_merged_24h <= merged_24h:
        free = 0
        notes.append(f"Calm pace: {merged_24h} PRs merged in the last 24 hours (platform-safety limit "
                     f"{max_merged_24h}). New tickets wait until the count drops.")
    if 0 < daily_cap <= runs_today:
        notes.append(f"Daily cap reached ({runs_today}/{daily_cap} office runs today).")
    paused, probe, free = usage_hold(open_issues, recent_results=recent_results, last_failure_at=last_failure_at,
                                     now=now, cooldown=cooldown, over_budget=over_budget, probe=probe,
                                     free=free, notes=notes)
    probe_waits = bool(probe and (busy or running))
    capped = free  # what the caps above allow; the usage check only holds it back
    if probe_waits:
        free = 0  # a check is already running; wait for its result
        notes.append("A usage pause is over, but a ticket is already running; waiting for it.")
    elif probe and free > 0:
        free = 1
        notes.append("A usage pause is over: starting one ticket to check Claude works again.")

    # High priority first, then bugs Dilshan reported, then retries (they already had their turn),
    # then the oldest ticket.
    candidates = sorted(
        (t for t in open_issues if eligible(t, owner=owner, pr_linked=pr_linked, stuck=stuck_numbers,
                                            open_numbers=open_numbers, milestones=milestones, build_ideas=build_ideas,
                                            build_role_tickets=build_role_tickets, build_role_bugs=build_role_bugs)
         and (not essential_only or usage_scope.essential_ticket(t.labels))),
        key=lambda t: (PRIORITY not in t.labels, not (is_bug(t) and t.author == owner), FAILED not in t.labels,
                       t.number),
    )
    # Two jobs never build on the same files at once (#1934, clash_wait): a ready ticket waits this round.
    waits = waits or {}
    notes += [waits[t.number] for t in candidates if t.number in waits]
    candidates = [t for t in candidates if t.number not in waits]
    # Dilshan's first priority never waits behind the usage check (#1482): one priority ticket at a time still
    # starts, within the other caps.
    priority_through = (probe_waits and not paused and capped > 0
                        and not any(PRIORITY in t.labels for t in busy)
                        and any(PRIORITY in t.labels for t in candidates))
    if priority_through:
        candidates, free = [t for t in candidates if PRIORITY in t.labels], 1
    start: list[Ticket] = []
    # A ticket still building has no PR files yet, so the files it names hold others starting now (#1934).
    busy_files = {f: t.number for t in building for f in ticket_files(t)}

    def take(pool: list[Ticket], limit: int) -> None:
        for t in pool:
            if len(start) >= max(free, 0) or limit <= 0:
                break
            if t.lock in busy_areas or t in start:
                continue
            holder = next((busy_files[f] for f in sorted(ticket_files(t)) if f in busy_files), None)
            if holder:
                line = f"#{t.number} waits: it names a file that #{holder}, in progress, also names"
                if line not in notes:  # take() can see a ticket twice
                    notes.append(line)
                continue
            start.append(t)
            busy_areas.add(t.lock)
            busy_files.update({f: t.number for f in ticket_files(t) if f not in busy_files})
            limit -= 1

    if bug_slots > 0:
        # Each kind first fills its own share of the slots; whatever is still free then goes to
        # either kind, so a kind with nothing ready lends its slots to the other.
        bug_slots = min(bug_slots, slots)
        busy_bugs = sum(1 for t in building if is_bug(t))
        take([t for t in candidates if is_bug(t)], bug_slots - busy_bugs)
        take([t for t in candidates if not is_bug(t)], slots - bug_slots - (len(building) - busy_bugs))
    take(candidates, len(candidates))
    if priority_through and start:
        notes.append(f"A priority ticket starts anyway: #{start[0].number}.")
    if not candidates:
        notes.append("No ready tickets: everything open is blocked, held or already in progress.")
    return Plan(
        start=start,
        retry={t.number for t in start if FAILED in t.labels},
        stuck=stuck,
        free_slots=max(free, 0),
        notes=notes,
        ready=len(candidates),
        paused=paused,
        merge_first=merge_first,
        building=len(building),
    )
