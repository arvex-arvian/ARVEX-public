"""Which PR the merge queue takes next, leaving one, and bringing a skipped one back (#1476), split out of
`merge_queue` (#1709)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime

from .merge_queue_types import (
    BASE,
    BRANCH,
    CLASH,
    IDLE,
    PRIORITY,
    READY,
    SKIPPED_MAX,
    Forge,
    Outcome,
    QueuedPr,
    QueueState,
    Retry,
    Skip,
)


def _short(sha: str) -> str:
    return sha[:7]


def _rank(pr: QueuedPr) -> tuple[int, datetime, int]:
    rank = min((PRIORITY[label] for label in pr.labels if label in PRIORITY), default=2)
    return rank, pr.created_at, pr.number


def eligible(pr: QueuedPr) -> bool:
    """Approved, based on main, no clash, not a draft, and a branch name safe to hand to git."""
    return (pr.base == BASE and READY in pr.labels and CLASH not in pr.labels and not pr.draft
            and BRANCH.fullmatch(pr.branch) is not None and ".." not in pr.branch)


def _skipped_at(pr: QueuedPr, skipped: Mapping[int, Skip]) -> Skip | None:
    s = skipped.get(pr.number)
    return s if s is not None and s.head == pr.head_sha else None


def pick(prs: list[QueuedPr], skipped: Mapping[int, Skip]) -> QueuedPr | None:
    """The next PR: highest priority, then oldest. One skipped at its current head waits (see `_back`)."""
    ready = [p for p in prs if eligible(p) and _skipped_at(p, skipped) is None]
    return min(ready, key=_rank, default=None)


def _idle(state: QueueState, skipped: Mapping[int, Skip]) -> QueueState:
    return replace(IDLE, skipped=skipped, fixer_owed=state.fixer_owed)


def _skip(state: QueueState, why: str, retry: Retry = "") -> Outcome:
    skipped = {**state.skipped, state.pr: Skip(state.head, retry)}
    return Outcome(_idle(state, skipped), f"pr={state.pr} skipped: {why}", True)


def _drop(state: QueueState, why: str) -> Outcome:
    """Leave the PR in flight without skipping it: it is picked again in its turn."""
    return Outcome(_idle(state, state.skipped), f"pr={state.pr} dropped: {why}", True)


def _keep_open(skipped: Mapping[int, Skip], prs: list[QueuedPr]) -> dict[int, Skip]:
    open_now = {p.number for p in prs}
    kept = {n: s for n, s in skipped.items() if n in open_now}
    return dict(list(kept.items())[-SKIPPED_MAX:])


async def _back(skipped: Mapping[int, Skip], prs: list[QueuedPr], forge: Forge) -> list[int]:
    """Skipped PRs whose reason has passed at the same head: ci.yml re-run green, or the gate green late. Nothing
    pushes to an approved PR that is up to date, so without this a passing problem would keep it out for good."""
    back = []
    for pr in prs:
        s = _skipped_at(pr, skipped)
        if s is None or not s.retry or not eligible(pr):
            continue
        if s.retry == "ci" and await forge.ci_state(s.head) == "green":
            back.append(pr.number)
        elif s.retry == "gate" and await forge.gate_state(s.head) == "success":
            back.append(pr.number)
    return back
