"""Developer mode phrases: which dev command Dilshan meant, from casual or Sri Lankan English (#781).

One shared phrase router for the dev mode skills (#274, #775, #777 to #780), so each of them reads
the same phrases the same way. It is not a skill itself (it lives outside `arvex/skills/`, so it is
never loaded as one): a skill calls `dev_intent(text)` in its `match()`. It is pure, with no I/O and
no state.

The phrases are listed in `docs/VOICE_COMMANDS.md` under "Developer mode", and the tests read that
table. Matching is anchored at the start: read intents must be the whole text, write intents may
carry a free description after the trigger. So "remind me to file a bug" or "buy a ticket to Kandy"
never match, and neither does a bare "bug", "ticket", "change" or "feature".
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MAX_WORDS = 20

WRITE_INTENTS = frozenset({"bug", "feature"})  # every write needs a spoken yes (#48); reads never do

_LEADING = ("hey", "arvex", "arvix", "arvis", "please", "can you", "could you")
_EDGE = ("machan", "aney", "no", "ne", "ah", "men")
_LEAD_RE = re.compile(r"^(?:" + "|".join(_LEADING + _EDGE) + r")\b ?")
_TAIL_RE = re.compile(r" ?\b(?:" + "|".join(_EDGE + ("please",)) + r")$")

_FILLER = r"(?:no|ne|machan|men)"
_ARVEX_PART = (
    r"(?:you|your|arvex|the face|the voice|the reply|the replies|the captions|the wake word|the code|the app)"
)

_CHANGES = re.compile(
    r"(?:whats new|what (?:has )?changed|anything (?:new|changed)|what did the office do)"
    r"(?: (?:since yesterday|today|this week|since last time|in arvex|with you))?"
)
_EXPLAIN = re.compile(
    r"(?:explain|tell me|walk me through|show me) (?:how (?:you work|youre (?:made|built)|you were (?:made|built)"
    r"|arvex works|your code works)|your code|arvexs code)"
    r"|how (?:do you work|are you (?:made|built)|were you (?:made|built)|does arvex work|is arvex (?:made|built))"
)
_STATUS = re.compile(
    r"where are we (?:up to|now|at)|whats next|whats happening|whats the office (?:doing|working on)"
)
_NUMBER = r"(?:ticket|issue) (?:number )?(\d{1,6})"
_TICKET_STATUS = re.compile(
    rf"(?:what happened (?:to|with)|whats happening with|(?:whats the )?status of|any (?:news|update) on"
    rf"|hows|how is) {_NUMBER}"
    rf"|is {_NUMBER} (?:done|finished|fixed|merged|closed)"
    rf"|{_NUMBER} (?:done|finished|fixed|status|what happened)"
    r"|(\d{1,6}) (?:ticket|issue) (?:what happened|done|status)"
)
_FEATURE = re.compile(
    rf"(?:file|make|add|raise|put|log) (?:a |in a )?feature(?: {_FILLER})? (?:request|ticket|for)\b(.*)"
    r"|new feature (.+)"
)
_BUG = re.compile(
    r"(?:report|file|log|raise|put|make) (?:a |in a )?bug(?: report)?\b(.*)"
    r"|(?:put|file|make|raise|open|log) (?:a |in a )?ticket\b(.*)"
    rf"|(?:theres|there is) a bug(?:$| {_FILLER}\b(.*)| ((?:in|with) {_ARVEX_PART}\b.*))"
)
_CONNECTOR = re.compile(rf"^(?:{_FILLER} )*(?:(?:for|about|saying|that says|on)\b)? ?")


@dataclass(frozen=True)
class DevIntent:
    """A dev mode command: `intent` is one of changes, explain, status, bug, feature, ticket_status."""

    intent: str
    writes: bool = False
    ticket: int | None = None  # the number, for ticket_status
    description: str = ""  # free text after a bug or feature trigger ("" when none was given)


def clean(text: str) -> str:
    """Lower case, apostrophes dropped, other punctuation as spaces, wake words and edge fillers removed."""
    t = text.lower().replace("’", "'").replace("'", "")
    t = " ".join(re.sub(r"[^\w\s]|_", " ", t).split())
    while True:
        stripped = _TAIL_RE.sub("", _LEAD_RE.sub("", t)).strip()
        if stripped == t:
            return t
        t = stripped


def _description(rest: str | None) -> str:
    rest = _CONNECTOR.sub("", (rest or "").strip(), count=1).strip()
    return "" if rest in {"that", "this", "it"} else rest


def dev_intent(text: str) -> DevIntent | None:
    """The dev mode command in `text`, or None when it isn't one (most things said aren't)."""
    t = clean(text)
    if not t or len(t.split()) > MAX_WORDS:
        return None
    if _CHANGES.fullmatch(t):
        return DevIntent("changes")
    if _EXPLAIN.fullmatch(t):
        return DevIntent("explain")
    if _STATUS.fullmatch(t):
        return DevIntent("status")
    if m := _TICKET_STATUS.fullmatch(t):
        return DevIntent("ticket_status", ticket=int(next(g for g in m.groups() if g)))
    if m := _FEATURE.match(t):
        return DevIntent("feature", writes=True, description=_description(m.group(1) or m.group(2)))
    if m := _BUG.match(t):
        return DevIntent("bug", writes=True, description=_description(next((g for g in m.groups() if g), "")))
    return None
