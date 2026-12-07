"""How many Flow clips fit today's credits (#1109), split out of `flow.py` (#1767).
`from arvex.youtube.flow import X` still works for every name here."""

from __future__ import annotations

from dataclasses import dataclass

from .flow_ledger import CLIP_SECONDS, OK, daily_cap

# --- the plan ---

@dataclass(frozen=True)
class ClipPlan:
    shots: list[int]  # the shots to make, in order
    want: int  # how many shots are still without a clip
    cost_each: int
    credits_left: int
    cap: int  # today's most, after what the ledger already spent

    @property
    def total(self) -> int:
        return len(self.shots) * self.cost_each

    @property
    def seconds(self) -> int:
        return len(self.shots) * CLIP_SECONDS


def remaining(shots: list[int], rows: list[dict]) -> list[int] | None:
    """The shots with no ledger row yet, in order. None when the shot just before the first of them has no clip
    (it failed, or was left at `started`): the chain would start from a frame that isn't there."""
    done = {r["shot"]: r for r in rows}
    todo = [n for n in shots if n not in done]
    if todo and todo[0] != shots[0]:
        before = shots[shots.index(todo[0]) - 1]
        if done[before].get("state") != OK:
            return None
    return todo


def plan(shot_numbers: list[int], rows: list[dict], credits_left: int, cost: int, spent_today: int,
         cap: int) -> ClipPlan:
    """How many of the remaining shots fit: `credits_left` is what Flow shows, `spent_today` what the ledger
    spent today, `cap` the setting (clamped to MAX_DAILY here too)."""
    todo = remaining(shot_numbers, rows) or []
    room = max(0, min(credits_left, daily_cap(cap) - spent_today))
    fit = room // cost if cost > 0 else 0
    return ClipPlan(todo[:fit], len(todo), cost, credits_left, max(0, daily_cap(cap) - spent_today))
