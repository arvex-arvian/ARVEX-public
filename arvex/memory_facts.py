"""A remembered fact, its limits and what ARVEX says about memory. Split out of `arvex/memory.py` (#1731).

`from arvex.memory import X` keeps working for every public name here.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

MAX_FACT_CHARS = 200
MAX_FACTS = 200

# What ARVEX says. Claude may vary the wording a little; tests check these.
SAID_SAVED = "Noted. I'll remember that."
SAID_ACCEPTED = "Noted."
SAID_DECLINED = "Very well, I'll forget I asked."
SAID_FORGOT = "Forgotten."
SAID_NOTHING_TO_FORGET = "I don't have anything like that on file."
SAID_KNOWN = "I already have that."
SAID_SECRET = "I'd rather not keep that sort of thing. Better in a password manager."
SAID_TOO_LONG = "That's a bit much for me to keep. Could you give me the short version?"
SAID_FULL = "My notes are full, sir. Tell me one to forget first."
SAID_DB_FAILED = "I couldn't save that just now. Please try again in a moment."
SAID_NO_FACT = "Remember what, sir?"
SAID_NOTHING_PENDING = "Sorry, what should I remember?"
SAID_NOTHING_ON_FILE = "I don't have anything on file."
SAID_WIPE_CANCELLED = "Very well, nothing deleted."
SAID_WIPED = "Done. I've forgotten everything."
SAID_MEMORY_OFF = "My memory is switched off, sir."
SAID_PAGE_OPEN = "Here are my notes."
SAID_PAGE_CLOSED = "Closed."

READ_IN_FULL = 5  # up to this many facts are read aloud in full
READ_LATEST = 3  # longer lists give the count and this many of the newest

_FACT_OVERHEAD = 4  # the "- " and "; " around each fact in the prompt


class MemoryRefused(Exception):
    """A fact was not saved; ``str(exc)`` is what ARVEX should say."""


@dataclass(frozen=True)
class Fact:
    id: int
    text: str
    created_at: str
    last_used_at: str


def _sentence(text: str) -> str:
    return text if text.rstrip()[-1:] in ".!?" else text + "."


def spoken_list(facts: list[Fact], total: int) -> str:
    """What ARVEX says for "what do you remember about me?". `facts` are newest first."""
    if total == 0:
        return SAID_NOTHING_ON_FILE
    if total <= READ_IN_FULL:
        return "Here's what I have on file. " + " ".join(_sentence(f.text) for f in facts[:total])
    latest = " ".join(_sentence(f.text) for f in facts[:READ_LATEST])
    return f"I have {total} things on file. The latest: {latest} The rest are on the memory page."


def clean_fact(text: str) -> str:
    """One line, no square brackets (they delimit the notes block in the prompt)."""
    text = " ".join(str(text).split())
    return text.replace("[", "(").replace("]", ")")


def fact_key(text: str) -> str:
    """Two facts are the same if they differ only in case, spacing or a full stop, ! or ? at the end."""
    return clean_fact(text).casefold().rstrip(" .!?")


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")
