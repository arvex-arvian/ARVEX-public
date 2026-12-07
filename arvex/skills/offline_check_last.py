""""Did the offline check pass?" (#36): the last offline check result, in one or two sentences.

Reads only the file `python -m arvex.offline_check` saves (`arvex/offline_check_result.py`): the date, each step's
PASS/FAIL/SKIP and a short fix for a failed one. It never runs the check (that blocks every connection for the whole
process, which would cut off a live ARVEX), opens a connection or touches the mic. No Claude call.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from datetime import date
from pathlib import Path

from ..offline_check_result import BadResult, Result, load
from . import Skill, SkillContext

log = logging.getLogger(__name__)

COMMAND = "python -m arvex.offline_check"  # written form, for the log
SAID_COMMAND = "In a Command Prompt, run python dash m arvex dot offline check."
SAID_NONE = f"I have not run my offline check yet. {SAID_COMMAND}"
SAID_BROKEN = f"I couldn't read my last offline check. Running it again will fix that. {SAID_COMMAND}"
SAID_NO_RUN = f"I can't run that while I'm live, it would cut my own connection. {SAID_COMMAND}"

_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December")  # not strftime: that follows the PC's language
_LEAD = re.compile(r"^(?:(?:hey|ok|okay|arvex|arvix|arvis|please|can you|could you|tell me)\s+)+")
_CHECK = r"(?:the |your |my |an )?(?:last |latest )?offline (?:check|test)"
_ASK = re.compile(rf"(?:did|has|have) {_CHECK} pass(?:ed)?"
                  rf"|(?:what|how) (?:was|did) {_CHECK}(?: go| results?)?"
                  rf"|{_CHECK} results?"
                  r"|(?:are|were|have) you (?:been )?tested (?:offline|without (?:the )?internet)"
                  r"|did you pass (?:the |your )?offline (?:check|test)")
_RUN = re.compile(r"(?:run|start|do) (?:the |your |an )?offline (?:check|test)(?: now)?")


def _ordinal(n: int) -> str:
    suffix = "th" if 11 <= n % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def spoken_when(checked: date, today: date) -> str:
    """"today", "yesterday", "on the 3rd of December" (the year only if not this one)."""
    back = (today - checked).days
    if back == 0:
        return "today"
    if back == 1:
        return "yesterday"
    said = f"on the {_ordinal(checked.day)} of {_MONTHS[checked.month - 1]}"
    return said if checked.year == today.year else f"{said} {checked.year}"


def spoken(result: Result, today: date) -> str:
    """The reply: all passed, the first failed step and its fix, or the three that passed and no local brain."""
    when = spoken_when(result.checked, today)
    status = {s.name: s.status for s in result.steps}
    failed = next((s for s in result.steps if s.status == "FAIL"), None)
    if failed is not None:
        fix = f": {failed.fix}" if failed.fix else ""
        return f"My offline check failed {when}: {failed.name} failed{fix}."
    if all(v == "PASS" for v in status.values()):
        return f"My offline check passed {when}: hearing, wake word, voice and brain all worked with no internet."
    if status["brain"] == "SKIP" and all(status[n] == "PASS" for n in ("voice", "hearing", "wake word")):
        return (f"My offline check passed {when}: hearing, wake word and voice worked with no internet. "
                "The brain needs a local model.")
    return f"My offline check didn't finish {when}. Running it again will tell you more."  # skips with no fail


def _plain(text: str) -> str:
    t = " ".join(re.sub(r"[^\w\s]", " ", text.lower().replace("'", "").replace("’", "")).split())
    return _LEAD.sub("", t)


class OfflineCheckLastSkill(Skill):
    name = "offline_check_last"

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
            result = await asyncio.to_thread(load, self._path)
        except BadResult as exc:
            log.warning("Offline check result unreadable (%s); run %s again", exc, COMMAND)
            return SAID_BROKEN
        if result is None:
            log.info("No offline check result yet; run %s", COMMAND)
            return SAID_NONE
        return spoken(result, self._today())
