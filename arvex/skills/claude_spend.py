"""Ask what Claude has cost this month (#223): "how much have I spent on Claude?", "what's my Claude budget?".

Read from the usage ledger by `arvex.spendcap`, with no Claude call, so it still answers once the monthly cap
has paused live chat. The cap itself is `ARVEX_CLAUDE_MONTHLY_CAP_USD`. Owner only: a guest voice never gets it.
"""

from __future__ import annotations

import re

from ..spendcap import SpendCap
from . import Skill, SkillContext

_LEAD = re.compile(r"^(?:(?:hey|ok|okay|arvex|arvix|arvis|please|can you|could you|tell me)\s+)+")
_CLAUDE = r"(?:claude|the (?:claude )?api|the ai)"
_ASK = re.compile(
    rf"^(?:how much (?:have i|did i|have we|has arvex) (?:spent|spend|used) on {_CLAUDE}"
    rf"|how much (?:has|does|did) {_CLAUDE} cost(?: me| us)?"
    rf"|(?:whats|what is|how is|hows) (?:my |the )?{_CLAUDE} (?:budget|spending|spend|bill)"
    rf"|{_CLAUDE} (?:budget|spending|spend|bill))"
    r"(?: (?:this|so far this) month)?(?: so far)?$")


def _plain(text: str) -> str:
    t = " ".join(re.sub(r"[^\w\s]", " ", text.lower().replace("'", "").replace("’", "")).split())
    return _LEAD.sub("", t)


class ClaudeSpendSkill(Skill):
    name = "claude_spend"

    def __init__(self, cap: SpendCap | None = None) -> None:
        self.cap = cap

    def match(self, text: str) -> bool | None:
        return True if _ASK.match(_plain(text)) else None

    async def run(self, ctx: SkillContext, request: bool) -> str:
        brain = getattr(getattr(ctx, "assistant", None), "brain", None)
        cap = self.cap or getattr(brain, "spend_cap", None) or SpendCap.from_env()
        return await cap.status_line()
