"""Score a gig 0 to 100 (#857), worked out locally with no call to Claude. Split out of `gigs.py` (#1738)."""

from __future__ import annotations

from dataclasses import dataclass, field

from .gig_mail import Gig
from .offer import SERVICES, matches, never_take_reason

HOURLY_RATE = 45  # US$ an hour, Dilshan's freelance rate (ARVEX_FREELANCE_RATE)
WORTH_A_LOOK = 50  # gigs at or above this are read out and offered for a proposal


@dataclass
class Score:
    points: int  # 0 to 100
    service: str | None  # the matched service's name
    refused: str | None = None  # the never-take reason
    reasons: list[str] = field(default_factory=list)  # short plain notes, newest last

    @property
    def worth_a_look(self) -> bool:
        return self.refused is None and self.points >= WORTH_A_LOOK


def score(gig: Gig, rate: float = HOURLY_RATE) -> Score:
    """How well `gig` fits: never-take first, then the service, its priority, keyword hits and the budget."""
    words = f"{gig.title}\n{gig.text}"
    refused = never_take_reason(words)
    if refused:
        return Score(0, None, refused, ["on the never-take list"])
    found = matches(words)
    if not found:
        return Score(10, None, None, ["no service of ours matches"])
    service = found[0]
    rank = SERVICES.index(service)
    lowered = words.lower()
    hits = sum(1 for k in service.keywords if k in lowered)
    points = 60 - 6 * rank + min(hits - 1, 3) * 5
    reasons = [f"matches {service.name}"]
    if len(found) > 1:
        reasons.append("also " + ", ".join(s.name for s in found[1:3]))
    budget = gig.budget
    if budget is not None and budget.kind == "fixed":
        if budget.high >= service.price_usd * 2:
            points += 20
            reasons.append("budget well above our starting price")
        elif budget.high >= service.price_usd:
            points += 10
            reasons.append("budget covers our starting price")
        elif budget.high < service.price_usd / 2:
            points -= 30
            reasons.append("budget under half our starting price")
        else:
            points -= 10
            reasons.append("budget a little low")
    elif budget is not None:
        if budget.high >= rate:
            points += 15
            reasons.append("hourly rate meets ours")
        elif budget.high < rate * 0.6:
            points -= 30
            reasons.append("hourly rate far below ours")
        else:
            points -= 10
            reasons.append("hourly rate a little low")
    else:
        reasons.append("no budget given")
    return Score(max(0, min(100, points)), service.name, None, reasons)
