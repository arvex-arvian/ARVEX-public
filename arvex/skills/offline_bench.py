""""How fast are you offline?" (#41): the last offline bench result, in one or two sentences.

Reads only the file `scripts/offline_bench.py` saves (`offline_bench_result.py`): the warm medians for the voice,
hearing and local brain, the word accuracy and the date. It never runs the bench (that blocks every connection and
loads Kokoro and Whisper, which would cut off a live ARVEX), opens a connection or touches the mic. No Claude call.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from datetime import date
from pathlib import Path

from . import Skill, SkillContext
from .offline_bench_result import RESULT_FILE, BadResult, Result, load

log = logging.getLogger(__name__)

COMMAND = "python scripts/offline_bench.py"  # written form, for the log
SAID_NONE = "I haven't measured my offline speed yet. In a Command Prompt, run python scripts, offline bench dot py."
SAID_BROKEN = "I couldn't read the last offline result. Running the offline bench again will fix that."
SAID_NO_RUN = "I can't run that while I'm live, it cuts my own connection. Run it in a Command Prompt when I'm off."

_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December")  # not strftime: that follows the PC's language
_LEAD = re.compile(r"^(?:(?:hey|ok|okay|arvex|arvix|arvis|please|can you|could you|tell me)\s+)+")
_BENCH = r"(?:bench(?:mark)? )?"
_ASK = re.compile(r"how (?:fast|quick) are you (?:offline|without (?:the )?internet)"
                  rf"|(?:what (?:were|are) )?(?:your |the )?(?:last |latest )?offline {_BENCH}results?"
                  r"|(?:whats )?(?:your )?offline speed")
_RUN = re.compile(r"(?:run|start|do) (?:the |your |an )?offline bench(?:mark)?")


def _ordinal(n: int) -> str:
    suffix = "th" if 11 <= n % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def spoken_when(measured: date, today: date) -> str:
    """"measured today", "measured yesterday", "measured on the 28th of November" (the year only if not this one)."""
    back = (today - measured).days
    if back == 0:
        return "measured today"
    if back == 1:
        return "measured yesterday"
    said = f"the {_ordinal(measured.day)} of {_MONTHS[measured.month - 1]}"
    return f"measured on {said}" if measured.year == today.year else f"measured on {said} {measured.year}"


def spoken(result: Result, today: date) -> str:
    """The reply: warm medians to one decimal, "percent" spelled out, under 25 words."""
    brain = f"local brain {result.brain:.1f}" if result.brain is not None else "no local brain"
    return (f"Offline, {spoken_when(result.measured, today)}: voice {result.voice:.1f} seconds, "
            f"hearing {result.hearing:.1f}, {brain}. Hearing got {result.accuracy:.0f} percent of words right.")


def _plain(text: str) -> str:
    t = " ".join(re.sub(r"[^\w\s]", " ", text.lower().replace("'", "").replace("’", "")).split())
    return _LEAD.sub("", t)


class OfflineBenchSkill(Skill):
    name = "offline_bench"

    def __init__(self, path: Path | None = None, today: Callable[[], date] = date.today) -> None:
        self._path = path
        self._today = today

    def match(self, text: str) -> str | None:
        t = _plain(text)
        if _ASK.fullmatch(t):
            return "ask"
        if _RUN.fullmatch(t):
            return "run"
        return None

    async def run(self, ctx: SkillContext, request: str) -> str:
        if request == "run":
            return SAID_NO_RUN
        try:
            result = await asyncio.to_thread(load, self._path or RESULT_FILE)
        except BadResult as exc:
            log.warning("Offline bench result unreadable (%s); run %s again", exc, COMMAND)
            return SAID_BROKEN
        if result is None:
            log.info("No offline bench result yet; run %s", COMMAND)
            return SAID_NONE
        return spoken(result, self._today())
