"""What the mishear skill says, and how it reads its voice commands (moved out of `mishears.py`, #1751)."""

from __future__ import annotations

import re

SAID_ON = "Right. I'll keep a note when you correct me. It stays on this PC."
SAID_ALREADY_ON = "I'm already learning from your corrections."
SAID_OFF_KEPT = "Done. I've stopped noting corrections. Say forget my corrections to clear the old ones."
SAID_OFF = "Done. I've stopped noting corrections."
SAID_ALREADY_OFF = "I'm not noting corrections at the moment."
SAID_STATUS_ON = "Yes, sir. I've noted {n} so far."
SAID_STATUS_ON_NONE = "Yes, sir. Nothing noted yet."
SAID_STATUS_OFF = "No, that's off."
SAID_STATUS_OFF_KEPT = " I still have {n} noted."
OFFER = "You've corrected {h} to {m} twice. Shall I fix that for good?"
SAID_SAVE_FAILED = "I couldn't save that just now, sir."
CONFIRM_FORGET = "That deletes the {n} I've noted. Shall I?"
SAID_NOTHING_NOTED = "I haven't noted any corrections."
SAID_FORGOT = "Done. Your corrections are gone."
SAID_DELETE_FAILED = "I couldn't delete them just now. Please try again in a moment."

_NUMBER_WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")
_MAX_WORDS = 9
_LEADING = re.compile(r"^(?:(?:hey|ok|okay|arvex|arvix|arvis|please)\s+)+")
_TRAILING = re.compile(r"(?:\s+(?:please|sir))+$")
_COMMANDS = (
    ("on", re.compile(r"(?:start learning from|learn from|start noting) my corrections")),
    ("off", re.compile(r"(?:stop learning from|dont learn from|stop noting) (?:my corrections|me)")),
    ("status", re.compile(r"are you (?:learning from|noting) my corrections"
                          r"|how many corrections have you noted")),
    ("forget", re.compile(r"(?:forget|delete|clear) (?:all )?my corrections")),
)


def mishear_command(text: str) -> str | None:
    """"on", "off", "status" or "forget" for a whole-sentence command; None for anything else."""
    t = " ".join(re.sub(r"[^\w\s]", " ", text.lower().replace("'", "")).split())
    t = _TRAILING.sub("", _LEADING.sub("", t))
    if not t or len(t.split()) > _MAX_WORDS:
        return None
    for request, pattern in _COMMANDS:
        if pattern.fullmatch(t):
            return request
    return None


def _count(n: int) -> str:
    """"one correction", "three corrections", "12 corrections"."""
    word = _NUMBER_WORDS[n] if n < len(_NUMBER_WORDS) else str(n)
    return f"{word} correction" + ("" if n == 1 else "s")
