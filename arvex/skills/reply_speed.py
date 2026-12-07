"""How fast ARVEX replies today (#788): "how fast are you today?", "show my speed chart".

Reads the `Turn timing (from the end of your pause)` lines that arvex/assistant_parts/types.py writes to
logs/arvex.log after each spoken turn, in the log and its three rotated files. Typed turns and every other log
line are skipped, and nothing else from the log is read or spoken. Answered here with no Claude call.

Each line gives, from the end of the pause: `text` (speech to text done), `reply` (the first words of the answer
ready; older lines call it `first words`) and `voice` (the voice starts, so this is the time to the first word).
So speech to text is `text`, the brain `reply - text` and the voice `voice - reply`. A line with no reply
(`reply -`) counts the brain and voice together. The pause itself is a setting, not a step, and isn't in any number.

Reading the log lives in `reply_speed_log.py` and the averages in `reply_speed_report.py` (#1752); they are imported
back here, so `from arvex.skills.reply_speed import X` still works.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass  # noqa: F401
from datetime import date, timedelta  # noqa: F401
from pathlib import Path

from ..console import log_file
from . import Skill, SkillContext, strip_fillers
from .reply_speed_log import _LINE, _MARK, _NUM, LOG_BACKUPS, Turn, parse_line, read_turns  # noqa: F401
from .reply_speed_recent import RECENT_ASK, recent_sentence
from .reply_speed_report import (  # noqa: F401
    CARD_DAYS,
    MIN_TURNS,
    RECENT_DAYS,
    SLOW_RATIO,
    SLOW_SECONDS,
    Report,
    _mean,
    build,
    slowest,
)

log = logging.getLogger(__name__)

SAID_NONE = "I haven't timed any replies yet."
SAID_NOT_ENOUGH = "Not enough replies today yet."
SAID_CHART = "Here's the week."
SAID_NO_CHART = "There's nothing to chart yet."

_ASK = re.compile(r"how (?:fast|quick) are you(?: today)?|how (?:fast|quick) are your replies(?: today)?"
                  r"|whats your (?:reply |response )?speed(?: today)?|hows your (?:reply )?speed(?: today)?"
                  r"|are you (?:running )?slow today")
_SHOW = re.compile(r"show (?:me )?(?:my|the|your) (?:(?:reply )?speed chart|reply speed)")
_EXTRA = ("can you", "could you", "will you", "would you", "tell me", "for me", "now")

_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")  # not strftime: that follows the PC's language
# step -> (spoken, on the card)
_STEPS = {
    "stt": ("Speech to text", "speech to text"),
    "brain": ("The brain", "the brain"),
    "voice": ("The voice", "the voice"),
    "both": ("The brain and voice together", "brain + voice"),  # old or odd lines with no reply time
}


def _plain(text: str) -> str:
    return strip_fillers(text.replace("'", "").replace("’", ""), _EXTRA)


def _over(span: int) -> str:
    """'the last week', 'the last 3 days' or 'yesterday', so a short log never claims a week."""
    if span >= RECENT_DAYS:
        return "the last week"
    return "yesterday" if span == 1 else f"the last {span} days"


def spoken(r: Report) -> str:
    if not r.any_turns:
        return SAID_NONE
    if r.today is None:
        if r.recent is None:
            return SAID_NOT_ENOUGH
        if r.span == 1:
            return f"{SAID_NOT_ENOUGH} Yesterday I averaged {r.recent:.1f} seconds."
        return f"{SAID_NOT_ENOUGH} Over {_over(r.span)} I've averaged {r.recent:.1f} seconds."
    who = _STEPS[r.step or "stt"][0]
    are = "are" if r.step == "both" else "is"
    if r.trend == "slow":
        return (f"I'm slower than usual today: {r.today:.1f} seconds to my first word, against {r.recent:.1f} "
                f"{'yesterday' if r.span == 1 else 'over ' + _over(r.span)}. {who} {are} what's holding me up.")
    first = f"Today I'm averaging {r.today:.1f} seconds to my first word"
    if r.trend == "quick":
        first += f", quicker than {_over(r.span)}"
    elif r.trend == "same":
        first += f", about the same as {_over(r.span)}"
    return f"{first}. {who} {are} the slowest part."


def card(r: Report, today: date) -> dict | None:
    """The keyword arguments for hub.send_list, or None when no day has a number to draw."""
    if not r.days:
        return None
    items = [{"text": "Today" if day == today else _DAYS[day.weekday()], "value": round(avg, 1), "today": day == today}
             for day, avg in r.days]
    parts = []
    if r.recent is not None:
        where = "Yesterday" if r.span == 1 else f"Last {min(r.span, RECENT_DAYS)} days"
        parts.append(f"{where} {r.recent:.1f} s")
    if r.step is not None:
        parts.append(f"slowest: {_STEPS[r.step][1]}")
    return {
        "name": "Today —" if r.today is None else f"Today {r.today:.1f} s",
        "items": items,
        "kind": "bars",
        "label": "Reply speed · first word",
        "ref": None if r.recent is None else round(r.recent, 1),
        "note": " · ".join(parts),
        "slow": r.trend == "slow",
    }


class ReplySpeedSkill(Skill):
    name = "reply_speed"

    def __init__(self, log_path: Path | None = None, today: Callable[[], date] = date.today) -> None:
        self._path = log_path
        self._today = today

    def match(self, text: str) -> str | None:
        t = _plain(text)
        if RECENT_ASK.fullmatch(t):  # no day named: the last ten turns (#1962)
            return "recent"
        if _ASK.fullmatch(t):
            return "ask"
        if _SHOW.fullmatch(t):
            return "show"
        return None

    async def run(self, ctx: SkillContext, request: str) -> str:
        turns = await asyncio.to_thread(read_turns, self._path or log_file())
        if request == "recent":
            return recent_sentence(turns) or SAID_NONE
        today = self._today()
        report = build(turns, today)
        shown = card(report, today)
        if request == "show" and shown is None:
            return SAID_NO_CHART
        if shown is not None and ctx.hub is not None:
            try:
                await ctx.hub.send_list(**shown)
            except Exception:  # a face problem must never spoil the spoken answer
                log.warning("Reply speed card failed", exc_info=True)
        return SAID_CHART if request == "show" else spoken(report)
