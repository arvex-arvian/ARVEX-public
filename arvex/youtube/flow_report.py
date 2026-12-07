"""The credits a Flow run really used (#1493) and `flow_report.md` (#1109), split out of `flow.py` (#1767).
`from arvex.youtube.flow import X` still works for every name here."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .flow_ledger import CLIP_SECONDS, OK, REPORT
from .plan import ShortFolder

if TYPE_CHECKING:
    from .flow import ChainResult
    from .flow_plan import ClipPlan

# --- the credits a run really used (#1493) ---

def _count(value: object) -> int | None:
    """A credit number from the ledger, or None for anything that isn't one."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


@dataclass(frozen=True)
class ShotCost:
    shot: int
    credits: int
    estimate: bool  # the ledger cost, because Flow's balance wasn't read on both sides
    failed: bool  # `failed`, or left at `started`


@dataclass(frozen=True)
class CreditTally:
    """Estimated against real credits for some ledger rows. `after` is the last row's `credits_after` (None when
    Flow's balance wasn't read then): never `ChainResult.credits_left`, which can be the balance before a clip."""

    shots: list[ShotCost]
    real: int
    estimated: int
    after: int | None

    @property
    def attempted(self) -> int:
        return len(self.shots)

    @property
    def part_estimate(self) -> bool:
        return any(s.estimate for s in self.shots)

    @property
    def difference(self) -> int:
        return self.real - self.estimated


def credit_tally(rows: list[dict]) -> CreditTally:
    """Per shot: `credits_before - credits_after` when Flow showed both, else the ledger's cost (an estimate)."""
    shots: list[ShotCost] = []
    estimated = 0
    for r in sorted(rows, key=lambda r: r["shot"]):
        cost = _count(r.get("cost")) or 0
        estimated += cost
        before, after = _count(r.get("credits_before")), _count(r.get("credits_after"))
        used = before - after if before is not None and after is not None else None
        if used is None or used < 0:  # unread, or the balance went up (a new day's credits): no real figure
            shots.append(ShotCost(r["shot"], cost, True, r.get("state") != OK))
        else:
            shots.append(ShotCost(r["shot"], used, False, r.get("state") != OK))
    last = max(rows, key=lambda r: r["shot"]) if rows else {}
    return CreditTally(shots, sum(s.credits for s in shots), estimated, _count(last.get("credits_after")))


def difference_note(tally: CreditTally) -> str:
    d = tally.difference
    return "Same as estimated." if d == 0 else f"{abs(d)} {'more' if d > 0 else 'less'} than estimated."


# --- the report ---

STOP_NOTES = {
    "stopped": "Stopped by voice after the clip being made.",
    "board_changed": "The storyboard changed or lost its OK, so the run stopped.",
    "cap_reached": "The free credits for today ran out, so the chain is partial.",
    "cost_jumped": "A clip cost more credits than planned, so the run stopped.",
    "signed_out": "Flow asked for a sign-in.",
    "page_changed": "Flow's page didn't look as expected.",
    "cost_unread": "The cost of a clip couldn't be read.",
    "paid_dialog": "Flow showed a payment dialog; nothing was clicked.",
    "human_check": "Flow asked for a human check; nothing was tried.",
    "failed": "A clip didn't come out.",
    "timeout": "A clip ran past the time limit.",
    "frame_failed": "The last frame couldn't be grabbed, so the chain couldn't go on.",
    "unreachable": "Flow couldn't be reached.",
    "log_unreadable": "flow_log.json couldn't be read, so nothing more was spent.",
    "killed": "Stopped at once (kill switch). A clip being made then may have used its credits.",
}


def continuity_of(rows: list[dict], checked: dict[int, str] | None) -> list[str]:
    """One line per join (clip N into N+1): the check's answer, or "not checked"."""
    ok = sorted(r["shot"] for r in rows if r.get("state") == OK)
    return [f"- shot {a} to {b}: {(checked or {}).get(b, 'not checked')}" for a, b in zip(ok, ok[1:], strict=False)
            if b == a + 1]


def write_report(folder: ShortFolder, topic: str, result: ChainResult, rows: list[dict],
                 checked: dict[int, str] | None = None, chain: ClipPlan | None = None) -> None:
    """`flow_report.md`: clips made, length, credits (estimated against real when `chain` is given), time, why it
    stopped and a continuity note per join. Raises OSError."""
    made = [r for r in rows if r.get("state") == OK]
    total_time = sum(float(r.get("seconds") or 0) for r in rows)
    tally = credit_tally(rows)
    end = tally.after if rows else result.credits_left  # with no clip tried, the last read is still true
    left = "unknown" if end is None else end
    lines = [f"# Flow clips: {topic or 'Short'}", "",
             f"- Clips made: {len(made)} of {result.total} planned this run",
             f"- Total length: about {len(made) * CLIP_SECONDS} seconds",
             f"- Credits used this run: {result.spent}"]
    if chain is not None:
        lines += [f"- Estimated: {tally.estimated} for {tally.attempted} clips ({chain.cost_each} each)",
                  f"- Real: {tally.real}{' (part estimate)' if tally.part_estimate else ''}",
                  f"- Difference: {difference_note(tally)}",
                  f"- Balance before: {chain.credits_left}; after: {left}"]
    lines += [f"- Credits left in Flow at the end: {left}",
              f"- Total generation time: {total_time / 60:.1f} minutes", ""]
    lines.append("## How it ended")
    lines.append(STOP_NOTES.get(result.stop, "The run ended early.") if result.stop
                 else "Every planned clip was made.")
    lines += ["", "## Clips", "", "| shot | state | credits before | credits after | seconds |",
              "| --- | --- | --- | --- | --- |"]
    lines += [f"| {r['shot']} | {r.get('state')} | {r.get('credits_before')} | {r.get('credits_after')} | "
              f"{r.get('seconds')} |" for r in rows]
    lines += ["", "## Continuity (same car, colour, lighting)", ""]
    lines += continuity_of(rows, checked) or ["- no joins yet"]
    lines += ["", "Check each start frame (`clips/shot-NN-last.png`) for a visible watermark: one would carry "
              "into the next clip."]
    path = folder.path / REPORT
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(tmp, path)
