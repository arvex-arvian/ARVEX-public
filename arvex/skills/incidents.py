"""Open incidents (#1450): "any incidents?", "what incidents are open?", "incident report".

Read from `data/incidents.jsonl` (arvex/watch/incidents.py) after counting any new glitches. Answered here with
no Claude call. "Did anything go wrong today" and "any errors today" stay with the glitches skill.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from datetime import datetime

from .. import glitches
from ..schedule import spoken_time
from ..watch import incidents
from . import Skill, SkillContext, strip_fillers
from .glitches import _PLURALS, area, count_word

log = logging.getLogger(__name__)

SAID_NONE = "No open incidents."
SAID_UNREADABLE = "I couldn't read my incident list."

_ASK = re.compile(r"any incidents|what incidents are (?:open|there)|incident report|incidents"
                  r"|how many incidents(?: are open)?")
_EXTRA = ("can you", "could you", "tell me", "so far", "right now")


def _times(n: int) -> str:
    return "once" if n == 1 else "twice" if n == 2 else f"{count_word(n)} times"


def _since(row: incidents.Incident, now: datetime) -> str:
    at = glitches.parse_at(row.first_seen)
    if at is None:
        return ""
    now = now if now.tzinfo is not None else now.astimezone()
    at = at.astimezone(now.tzinfo)
    return f"since {spoken_time(at)}" if at.date() == now.date() else "since " + at.strftime("%A")


def plural(row: incidents.Incident) -> str:
    base, _, rest = row.kind.partition(":")
    if base in ("error", "warning"):
        return _PLURALS[base] + area(rest.split(":", 1)[0])
    return _PLURALS.get(base, "glitches")


def answer(rows: list[incidents.Incident], now: datetime) -> str:
    """What ARVEX says for the open incidents. An open crash is named first, then the most frequent one."""
    if not rows:
        return SAID_NONE
    n = len(rows)
    said = f"{count_word(n)} open incident{'' if n == 1 else 's'}."
    crash = next((r for r in sorted(rows, key=lambda r: r.last_seen, reverse=True) if r.source == "lifeline"), None)
    if crash is not None:
        what = "crashed" if crash.kind == "crash:error" else "hit a fatal error"
        said += f" ARVEX {what}, {_times(crash.count)} {_since(crash, now)}."
    rest = [r for r in rows if r is not crash]
    if rest:
        top = max(rest, key=lambda r: (r.count, r.last_seen))
        said += f" The most frequent: {plural(top)}, {_times(top.count)} {_since(top, now)}."
    return said


class IncidentsSkill(Skill):
    name = "incidents"

    def __init__(self, clock: Callable[[], datetime] = glitches._now) -> None:
        self.clock = clock

    def match(self, text: str) -> str | None:
        plain = strip_fillers(text.replace("'", "").replace("’", ""), _EXTRA)
        return "open" if _ASK.fullmatch(plain) else None

    def _read(self) -> list[incidents.Incident]:
        watcher = glitches.current()
        log_ = incidents.IncidentLog()
        incidents.sync_glitches(log_, watcher.log if watcher is not None else glitches.GlitchLog())
        return log_.open()

    async def run(self, ctx: SkillContext, request: str) -> str:
        try:
            rows = await asyncio.to_thread(self._read)
        except Exception as exc:  # a locked or broken file: say so, never "no open incidents"
            log.warning("Couldn't read the incident list (%s)", type(exc).__name__)
            return SAID_UNREADABLE
        return answer(rows, self.clock())
