"""What ARVEX's thinking cost (#966): "how much have you used today?", "…this week", "…this month".

Read from the usage ledger (`arvex/usage.py`) with no Claude call. The dollars are spoken only here and on the
private local page (`/usage`); anything that leaves the PC uses `public_shares`, which has percentages only.
"""

from __future__ import annotations

import asyncio
import logging
import re

from ..usage import API, FREE, MAX, PERIOD_NAMES, ledger, period_start
from . import Skill, SkillContext

log = logging.getLogger(__name__)

SAID_UNREADABLE = "I can't read my usage numbers just now."
_LEAD = re.compile(r"^(?:(?:hey|ok|okay|arvex|arvix|arvis|please|can you|could you|tell me)\s+)+")
_WHEN = r"(?: (?P<when>today|this week|this month|so far today|so far this week|so far this month))?"
_ASK = re.compile(
    rf"^(?:how much (?:have you|did you) (?:used|use|spent|spend)"
    rf"|what (?:did|have) you cost(?: me)?"
    rf"|(?:your )?usage){_WHEN}$")
_PERIOD = {"today": "today", "week": "week", "month": "month"}


def _plain(text: str) -> str:
    t = " ".join(re.sub(r"[^\w\s]", " ", text.lower().replace("'", "").replace("’", "")).split())
    return _LEAD.sub("", t)


def usage_command(text: str) -> str | None:
    """"today", "week" or "month" for a usage question (today when none is named), else None."""
    m = _ASK.match(_plain(text))
    if m is None:
        return None
    when = m.group("when") or "today"
    return next(p for word, p in _PERIOD.items() if word in when)


def _dollars(amount: float) -> str:
    return f"${amount:,.2f}"


def spoken(summary, period: str) -> str:
    name = PERIOD_NAMES[period]
    if summary.calls == 0:
        return f"Nothing used yet {name}."
    api = summary.sources[API]
    parts = [f"{name[0].upper() + name[1:]}: about {_dollars(api.cost_usd)} on the API."]
    shares = [(round(summary.share(s) * 100), label) for s, label in
              ((API, "on the API"), (MAX, "on the Max plan"), (FREE, "on free models"))]
    shown = [f"{pct}% {label}" for pct, label in shares if pct]
    shown[0] = shown[0].replace("% ", "% of jobs ", 1)
    parts.append((", ".join(shown[:-1]) + " and " + shown[-1] if len(shown) > 1 else shown[0]) + ".")
    saved = summary.sources[MAX].cost_usd
    if round(saved, 2) > 0:
        parts.append(f"The Max plan saved about {_dollars(saved)}.")
    return " ".join(parts)


class UsageReportSkill(Skill):
    name = "usage_report"

    def __init__(self, source=None) -> None:
        self.source = source

    def match(self, text: str) -> str | None:
        return usage_command(text)

    async def run(self, ctx: SkillContext, request: str) -> str:
        source = self.source or ledger
        try:
            summary = await asyncio.to_thread(source.summary, period_start(request))
        except Exception as exc:  # read() already skips bad lines; this is the last guard
            log.warning("Couldn't read the usage ledger (%s)", type(exc).__name__)
            return SAID_UNREADABLE
        return spoken(summary, request)
