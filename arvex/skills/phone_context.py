"""Today's calendar and city from the iPhone (#123): "what's on today", "where am I", "forget my phone calendar".

ARVEX answers from what the "ARVEX context" Shortcut last sent (arvex/phonecontext.py), with no call to
Claude. Every line is ARVEX's own template, so an event title someone else wrote is only ever read out,
never followed. The Shortcut's steps are in shortcuts/README.md.
"""

from __future__ import annotations

import re

from ..phonecontext import PhoneContext, PhoneEvent, shared_phone_context
from . import Skill, SkillContext
from .timers import spoken_clock

MAX_SPOKEN = 5
NO_DATA = "Nothing from your phone yet. Run the ARVEX context Shortcut on your iPhone."
CLEAR = "Your calendar's clear today."
ALL_DONE = "That's everything on your calendar for today."
NO_CITY = "Your phone didn't send a city."
FORGOTTEN = "Done. I've forgotten what your phone sent."
NOTHING_TO_FORGET = "There was nothing from your phone to forget."
_COUNTS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]

_FILLER = re.compile(r"\b(?:hey|arvex|arvix|arvis|please|can you|could you|will you|would you|tell me)\b")
_WHATS = r"what(?:s| s| is)"
_TODAY = re.compile(rf"{_WHATS} on (?:for )?today|(?:{_WHATS}|what does) my day look(?:ing)?(?: like)?(?: today)?")
_WHERE = re.compile(r"where am i(?: now| right now)?|(?:what|which) city am i in")
_FORGET = re.compile(r"(?:forget|clear|delete) (?:my |the )?(?:i ?)?phone(?: s|s)? calendar")


def _plain(text: str) -> str:
    t = re.sub(r"[^\w\s]", " ", text.lower())
    return " ".join(_FILLER.sub(" ", t).split())


def _count(n: int) -> str:
    return _COUNTS[n] if n < len(_COUNTS) else str(n)


def _when(event: PhoneEvent, now) -> str:
    if event.all_day:
        return "all day"
    if event.start <= now:
        return f"now until {spoken_clock(event.end)}"
    return f"at {spoken_clock(event.start)}"


def day_line(context: PhoneContext) -> str:
    """Today's remaining events, all-day first, at most MAX_SPOKEN, then "and N more"."""
    data = context.today()
    if data is None:
        return NO_DATA
    if not data[1]:
        return CLEAR
    events = context.remaining()
    if not events:
        return ALL_DONE
    now = context.clock()
    head = f"You have {_count(len(events))} thing{'' if len(events) == 1 else 's'} left today"
    parts = [f"{_when(e, now)}, {e.title}" for e in events[:MAX_SPOKEN]]
    more = len(events) - MAX_SPOKEN
    tail = f", and {_count(more)} more" if more > 0 else ""
    return f"{head}: {'; '.join(parts)}{tail}."


def where_line(context: PhoneContext) -> str:
    data = context.today()
    if data is None:
        return NO_DATA
    return f"Your phone says you're in {data[0]}." if data[0] else NO_CITY


class PhoneContextSkill(Skill):
    name = "phone_context"

    def __init__(self, context: PhoneContext | None = None) -> None:
        self.context = context if context is not None else shared_phone_context()

    def match(self, text: str) -> str | None:
        t = _plain(text)
        if _TODAY.fullmatch(t):
            return "today"
        if _WHERE.fullmatch(t):
            return "where"
        if _FORGET.fullmatch(t):
            return "forget"
        return None

    async def run(self, ctx: SkillContext, request: str) -> str:
        if request == "forget":
            return FORGOTTEN if self.context.forget() else NOTHING_TO_FORGET
        if request == "where":
            return where_line(self.context)
        return day_line(self.context)
