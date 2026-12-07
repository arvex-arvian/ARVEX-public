"""The merge queue (#1476): approved PRs merge one at a time, each up to date with main, and a clash goes to the fixer.

Twelve PRs clashed with main on 9 Nov because approved PRs merged in bursts while the conflict fixer waited behind
review jobs. The queue replaces the merge helper: it is the only thing that merges. A plain script on the PC
(`scripts/merge_queue.py`) calls `step()` until there is nothing more to do this tick. This module holds the decisions
only; Gitea and git come in through the small `Forge` and `Git` protocols, so tests use fakes.

One PR is in flight at a time:

    pick -> catch up with main -> wait for ci.yml -> carry the approval -> wait for the Approval gate -> merge
              | conflict: label merge-conflict, start the fixer, pick the next PR
                                     | red, no run after 20 min, or not done in 2 h: skip until it is green
                                                        | gate failed or not green in 15 min: skip until it is
                                                        | not carryable: skip until its head changes

It never force-pushes (the catch-up is a merge commit), never merges a PR without `ready-to-merge` (read again just
before the merge), and merges with Gitea's `head_commit_id`, so a head that moved is refused and nothing is half
merged. Nothing happens while the office is paused or its pause can't be read. Log lines carry PR numbers, states and
short shas only, never titles or tokens.

Split (#1709): the constants and types live in `merge_queue_types.py`, the parsers and saved state in
`merge_queue_parse.py`, picking and leaving a PR in `merge_queue_pick.py`. All are re-exported here.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

from .merge_queue_parse import (  # noqa: F401
    _skip_from_json,
    _when,
    parse_ci,
    parse_gate,
    parse_pr,
    state_from_json,
    state_to_json,
)
from .merge_queue_pick import (  # noqa: F401
    _back,
    _drop,
    _idle,
    _keep_open,
    _rank,
    _short,
    _skip,
    _skipped_at,
    eligible,
    pick,
)
from .merge_queue_types import (  # noqa: F401
    _SHA,
    BASE,
    BRANCH,
    CI_STUCK,
    CI_WAIT,
    CLASH,
    GATE_CONTEXT,
    GATE_WAIT,
    IDLE,
    PRIORITY,
    READY,
    SKIPPED_MAX,
    Approval,
    CatchUp,
    CatchUpResult,
    CiState,
    Forge,
    ForgeDown,
    GateState,
    Git,
    Outcome,
    Phase,
    QueuedPr,
    QueueState,
    Retry,
    Skip,
)


async def step(state: QueueState, forge: Forge, git: Git, now: datetime, dry_run: bool = False) -> Outcome:
    """One move of the queue. Raises ForgeDown when Gitea or git can't be reached: the caller keeps the old state.
    `dry_run` stops before the first write and says what it would do."""
    paused = await forge.office_paused()
    if paused is not False:
        why = "the office is paused" if paused else "the office's pause can't be read"
        return Outcome(state, f"waiting: {why}, nothing merges", False)
    if state.fixer_owed:
        if dry_run:
            return Outcome(state, "dry run: would start the conflict fixer owed from an earlier tick", False)
        await forge.dispatch_fixer()
        return Outcome(replace(state, fixer_owed=False), "conflict fixer started (owed from an earlier tick)", True)
    prs = await forge.open_prs()
    state = replace(state, skipped=_keep_open(state.skipped, prs))
    if state.phase == "idle":
        back = await _back(state.skipped, prs, forge)
        if back:
            skipped = {n: s for n, s in state.skipped.items() if n not in back}
            return Outcome(replace(state, skipped=skipped),
                           "; ".join(f"pr={n} back in the queue: what skipped it is green now" for n in back), True)
        return await _start(state, prs, forge, git, now, dry_run)
    current = next((p for p in prs if p.number == state.pr), None)
    if current is None:
        return Outcome(_idle(state, state.skipped), f"pr={state.pr} closed or merged elsewhere", True)
    if current.head_sha != state.head:
        return _drop(state, f"its head moved to {_short(current.head_sha)}")
    if not eligible(current):
        return _drop(state, f"no longer ready ({READY} gone, {CLASH} on, or not based on {BASE})")
    if state.phase == "waiting_ci":
        return await _wait_ci(state, forge, now)
    return await _wait_gate(state, forge, git, now, dry_run)


async def _start(state: QueueState, prs: list[QueuedPr], forge: Forge, git: Git, now: datetime,
                 dry_run: bool) -> Outcome:
    pr = pick(prs, state.skipped)
    if pr is None:
        return Outcome(state, "queue empty", False)
    if dry_run:
        return Outcome(state, f"pr={pr.number} dry run: would catch it up with {BASE} and wait for its CI", False)
    done = await git.catch_up(pr.branch, pr.head_sha)
    if done.result == "moved":
        return Outcome(state, f"pr={pr.number} head moved during the catch-up; trying again next tick", False)
    if done.result == "conflict":
        await forge.add_label(pr.number, CLASH)  # first: the fixer finds its PRs by this label
        clash = f"pr={pr.number} clashes with {BASE} {_short(done.main)}: labelled {CLASH}"
        try:
            await forge.dispatch_fixer()
        except ForgeDown:
            # The label keeps the PR out of pick(), so nothing would try the dispatch again: owe it instead.
            return Outcome(replace(state, fixer_owed=True), f"{clash}, conflict fixer not started: next tick", False)
        return Outcome(state, f"{clash}, conflict fixer started", True)
    flight = replace(state, phase="waiting_ci", pr=pr.number, head=done.head, main=done.main, since=now, nudged=False)
    if done.result == "pushed":
        return Outcome(flight, f"pr={pr.number} state=waiting_ci caught up with {BASE} {_short(done.main)}: "
                               f"new head {_short(done.head)}", False)
    return Outcome(flight, f"pr={pr.number} state=waiting_ci already up to date with {BASE}", True)


async def _wait_ci(state: QueueState, forge: Forge, now: datetime) -> Outcome:
    ci = await forge.ci_state(state.head)
    if ci == "green":
        return Outcome(replace(state, phase="waiting_gate", since=now, nudged=False),
                       f"pr={state.pr} state=waiting_gate ci=green", True)
    if ci == "red":
        return _skip(state, f"ci.yml is red on {_short(state.head)}", "ci")
    waited = now - state.since if state.since is not None else timedelta(0)
    if ci == "none" and waited >= CI_WAIT:
        return _skip(state, f"no ci.yml run on {_short(state.head)} after {int(CI_WAIT.total_seconds() // 60)} min",
                     "ci")
    if waited >= CI_STUCK:
        return _skip(state, f"ci.yml still {ci} on {_short(state.head)} after "
                            f"{int(CI_STUCK.total_seconds() // 3600)} h", "ci")
    return Outcome(state, f"pr={state.pr} state=waiting_ci ci={ci}", False)


async def _wait_gate(state: QueueState, forge: Forge, git: Git, now: datetime, dry_run: bool) -> Outcome:
    gate = await forge.gate_state(state.head)
    if gate == "success":
        return await _merge(state, forge, dry_run)
    if gate == "failure":
        return _skip(state, f"the Approval gate failed on {_short(state.head)}", "gate")
    if not state.nudged:
        approval = await git.approval(await forge.issue_comments(state.pr), state.head)
        if approval.kind == "no":
            return _skip(state, f"not carryable: {approval.reason}")
        if dry_run:
            what = "post the carried approval and start" if approval.kind == "carry" else "start"
            return Outcome(state, f"pr={state.pr} dry run: would {what} the Approval gate", False)
        if approval.kind == "carry":
            await forge.post_comment(state.pr, approval.comment)
        await forge.dispatch_gate()
        how = "approval carried, gate started" if approval.kind == "carry" else "gate started"
        return Outcome(replace(state, since=now, nudged=True), f"pr={state.pr} state=waiting_gate {how}", False)
    waited = now - state.since if state.since is not None else timedelta(0)
    if waited >= GATE_WAIT:
        return _skip(state, f"the Approval gate is still {gate} after {int(GATE_WAIT.total_seconds() // 60)} min",
                     "gate")
    return Outcome(state, f"pr={state.pr} state=waiting_gate gate={gate}", False)


async def _merge(state: QueueState, forge: Forge, dry_run: bool) -> Outcome:
    """The last look before the merge: `step()` has just read the labels and head; main must not have moved since."""
    main = await forge.main_sha()
    if main != state.main:
        return _drop(state, f"{BASE} moved to {_short(main)}; catching it up again")
    if dry_run:
        return Outcome(state, f"pr={state.pr} dry run: would merge {_short(state.head)}", False)
    if not await forge.merge(state.pr, state.head):
        # Skipped, not dropped: a refusal that holds (a protection rule, a clash Gitea sees) would block the queue.
        return _skip(state, "Gitea refused the merge (head moved or not mergeable)")
    return Outcome(_idle(state, state.skipped), f"pr={state.pr} merged {_short(state.head)}", True)
