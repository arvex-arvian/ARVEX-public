"""The clipboard's fixed lines, limits and phrases (pure, no I/O). Split from clipboard.py (#1748)."""

from __future__ import annotations

import re

from ..actionlog import mask_text

MAX_READ = 3500  # the brain cuts any tool result at 4,000 characters, so the note must fit before that
MAX_WRITE = 10_000
NO_TEXT = "There's no text on the clipboard."
BUSY = "The clipboard is busy, try again."
CANT = "I can't reach the clipboard here."
PRIVATE = "That looks private, so I won't read it."
DONE = "Done."
NOT_SAID = "You need to say it yourself. I only copy my last reply or words you spoke."
NO_REPLY = "I haven't said anything yet that I could copy."
OUTSIDE_REPLY = "That reply used outside text, so I need your yes first."
TOO_LONG = f"That's too long to copy. The limit is {MAX_WRITE:,} characters."
NOTHING = "There's nothing to copy."
NO_YES = "I need your yes first."
CUT_NOTE = f"Only the first {MAX_READ:,} characters were read.\n"
CUT_OFF_MARK = " (cut off by the user)"  # the same words assistant.py adds to a reply Dilshan talked over
RETRIES = 5
RETRY_WAIT = 0.05  # seconds between tries while another app has the clipboard open


# --- words (pure, no I/O) -----------------------------------------------------------------

_LEAD = r"(?:(?:hey |ok |okay )?arvex[, ]+)?(?:(?:please|can you|could you|will you|would you) )*"
_TAIL = r"(?: please)?[.!]?"
_COPY_THAT = re.compile(
    rf"{_LEAD}copy (?:that|what you (?:just )?said|your (?:last |latest )?(?:reply|answer|response))"
    rf"(?: to (?:the |my )?clipboard)?{_TAIL}", re.I)
# Curly quotes are written as code points so this file stays ASCII (Windows tests read sources as cp1252).
_OPEN_QUOTES = "'" + '"' + chr(0x2018) + chr(0x201C)
_CLOSE_QUOTES = "'" + '"' + chr(0x2019) + chr(0x201D)
_COPY_WORDS = re.compile(
    rf"{_LEAD}copy\s+(?P<q>[{_OPEN_QUOTES}])(?P<quoted>.+?)[{_CLOSE_QUOTES}]\s+to\s+(?:the\s+|my\s+)?clipboard{_TAIL}"
    rf"|{_LEAD}copy\s+(?P<plain>.+?)\s+to\s+(?:the\s+|my\s+)?clipboard{_TAIL}", re.I | re.S)
_CLEAR = re.compile(rf"{_LEAD}(?:clear|empty) (?:the |my )?clipboard{_TAIL}", re.I)
_REFERENCES = frozenset({"that", "this", "it", "them", "those", "these"})
MAX_REQUEST = 600  # a longer sentence is a question for Claude, not a command


def spoken_read(text: str) -> str:
    """What Claude is given for the clipboard text: cut, with the note first so it can't be cut off."""
    cut = len(text) > MAX_READ
    body = mask_text(text[:MAX_READ], MAX_READ * 2).strip()  # known secret shapes become [masked]
    return (CUT_NOTE if cut else "") + body
