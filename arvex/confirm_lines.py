"""What a confirmation question says and hears: the answer kinds, the spoken lines and the action sentence.

Moved out of `confirm.py` (#1732); `arvex.confirm` imports every name here back, so old imports work.
"""

from __future__ import annotations

import logging
import random
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol

from .text import clean_for_speech
from .tools.base import Tier, Tool

log = logging.getLogger("arvex.confirm")  # moved code keeps logging under its old name

ANSWER_SECONDS = 10.0  # from the end of the question
MAX_ACTION_WORDS = 15
MAX_EDIT_CHARS = 300
# What a "no, change it" answer starts with. Anything else unclear is still just cancelled.
_EDIT_START = re.compile(r"(?i)(no|nope|nah|actually|change|make|say|tell|put|instead|rather|save|wait)\b")

# What the listener heard. PLAYED and FAILED only come back from ask().
SPEECH, TYPED, TAP, ESCAPE, SILENCE, ERROR, PLAYED, FAILED = (
    "speech", "typed", "tap", "escape", "silence", "error", "played", "failed")
PHONE = "phone"  # approved on a paired phone with Face ID (#14)


@dataclass(frozen=True)
class Heard:
    kind: str
    text: str = ""
    speaker: Any = None  # voiceid.SpeakerCheck for a spoken answer while voice lock is on (#131), else None


class ConfirmIO(Protocol):
    async def ask(self, line: str) -> Heard:
        """Speak the question. PLAYED, FAILED (no voice), or TAP/ESCAPE if cut short."""

    async def hear(self, timeout: float) -> Heard:
        """Open the mic for up to `timeout` seconds: SPEECH, TYPED, TAP, PHONE, ESCAPE, SILENCE or ERROR."""

    async def say(self, line: str) -> None:
        """Speak a short line; never raises."""


ASK_CONFIRM = "{action}. Shall I go ahead?"
ASK_STRONG = "{action}. That can't be undone, so say 'yes, do it' if you're sure."
ASK_STRONG_REVERSIBLE = ("{action}. Since this came up after reading mail, say 'yes, do it' "
                         "if you're sure.")
ASK_FALLBACK ="I'd like to use {tool}. Shall I?"
CANCELLED_NO = ("Right, leaving it alone.", "Understood, I won't.", "Very well, nothing sent.")
CANCELLED_SILENCE = ("No answer, so I've left it. Just ask again if you want it done.",
                     "I didn't hear back, so I've held off.")
CANCELLED_UNCLEAR = ("I didn't catch a clear yes, so I've left it.",)
# One re-ask for an unclear spoken answer to a CONFIRM question (#1963), then the second cancel line.
REASK = "Sorry, was that a yes?"
CANCELLED_UNCLEAR_AGAIN = ("I still didn't catch a clear yes, so I've left it.",)
CANCELLED_STRONG = ("That one needs the full phrase, so I've held off. Ask again if you mean it.",)
TAP_NOT_ENOUGH = "A tap isn't enough for that one. Say 'yes, do it', or press Escape to cancel."
# Voice lock on the answer (#131)
SAY_MORE = "Say 'yes, go ahead' so I know it's you."
SAY_MORE_STRONG = "Say 'yes, do it' again so I know it's you."
NOT_YOUR_VOICE = "That yes wasn't your voice, so I've left it."
STILL_NOT_SURE = "I still couldn't tell it was you, so I've left it. Press the hotkey to say yes instead."
LockRefused = Callable[[Tool, Any], Awaitable[None]]  # (tool, voiceid.SpeakerResult or None)
BUSY = "One thing at a time. I'm still waiting on your answer about the last one."


def pick(options: tuple[str, ...], last: str | None) -> str:
    """A random line, never the same one twice in a row."""
    choices = [o for o in options if o != last] or list(options)
    return random.choice(choices)


def describe_action(tool: Tool, args: dict, tier: Tier, prefix: str = "") -> str:
    """One sentence for the exact action, from the tool's own phrase, or a plain fallback. `prefix` is the
    caller's fixed text in front ("From your phone: "), never anything from a request."""
    phrase = ""
    try:
        phrase = clean_for_speech(tool.describe(args) or "").strip().rstrip(".!?")
    except Exception:  # a broken phrase must still end in a safe question
        log.warning("Describing %s failed; using the plain question.", tool.name)
    if not phrase:
        return ASK_FALLBACK.format(tool=tool.name.replace("_", " "))
    words = phrase.split()
    limit = getattr(tool, "max_describe_words", None)  # a longer read-back for a tool that carries content
    if limit is None and len(words) > MAX_ACTION_WORDS * 2:
        phrase = " ".join(words[:MAX_ACTION_WORDS]) + " and so on"
    elif limit is not None and len(words) > limit:
        phrase = " ".join(words[:limit]) + " and so on"
    if prefix:
        phrase = prefix + phrase
    if tier is not Tier.STRONG:
        return ASK_CONFIRM.format(action=phrase)
    return (ASK_STRONG if getattr(tool, "irreversible", True) else ASK_STRONG_REVERSIBLE).format(action=phrase)


ConfirmEvent = Callable[[dict], None]  # sync and quick: it must not block
