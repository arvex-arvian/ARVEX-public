"""Email text helpers and spoken lines (split from `email.py`, #1764): cleaning mail for speaking and the read-back.

Re-exported from `arvex.tools.email`, so `email.<name>` keeps working.
"""

from __future__ import annotations

import html
import re

MAX_ITEMS = 5
SNIPPET_CHARS = 200
BODY_CHARS = 2000
SESSION_ITEMS = 10
SESSION_SECONDS = 15 * 60
MAX_SEND_BODY = 2000
MAX_SUBJECT = 120
READ_BACK_WORDS = 45  # a body up to this long is read out whole
READ_BACK_CUT = (25, 40)  # a longer one stops at a full stop in this word range, else at the last

SAID_NONE = "No new email."
SAID_UNREACHABLE = "I couldn't reach your mail."
SAID_NOT_SIGNED_IN = "Your email isn't set up yet. It needs the sign-in command on the PC."
SAID_NO_SEND = "Sending isn't set up yet. It needs the sign-in command on the PC."
SAID_SEND_FAILED = "I couldn't reach your mail, so nothing was sent."
SAID_SEND_UNSURE = "I couldn't confirm it went. Check your sent folder before trying again."
SAID_WHICH_MAIL = "I'm not sure which email you mean. Ask me to read it first."
SAID_NO_BODY = "What should it say?"
SAID_TOO_LONG = "That's too long to send by voice. Try a shorter message."
SAID_BAD_ADDRESS = "That doesn't look like a valid email address."
SAID_NO_REPLY_ADDRESS = "I don't have an address to reply to for that email."
SAID_DRAFT_SAVED = "Saved as a draft."

_DROP = re.compile(r"(?is)<(script|style|head)\b.*?</\1\s*>")
_BREAKS = re.compile(r"(?i)<\s*(br|/p|/div|/li|/tr|/h\d)\b[^>]*>")
_TAGS = re.compile(r"<[^>]*>")
_URL = re.compile(r"(?i)\b(?:https?://|www\.)\S+")
_ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_SPACE = re.compile(r"\s+")


def clean(text: str, limit: int) -> str:
    """Plain text: tags gone, entities decoded, links and addresses replaced, trimmed to ``limit``."""
    text = _BREAKS.sub(" ", _DROP.sub(" ", text or ""))
    text = html.unescape(_TAGS.sub(" ", text))
    text = _ADDRESS.sub("an address", _URL.sub("a link", text))
    text = _SPACE.sub(" ", text).strip()
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def _sender(name: str) -> str:
    return clean(name, 60) or "an unknown sender"


_SPOKEN = {"@": " at ", ".": " dot ", "-": " dash ", "_": " underscore ", "+": " plus "}
_DIGITS = "zero one two three four five six seven eight nine".split()


def spoken_address(address: str) -> str:
    """"sam.lee@example.com" as "sam dot lee at example dot com". Only a new address is ever spoken."""
    out = []
    for ch in address.lower():
        out.append(f" {_DIGITS[int(ch)]} " if ch.isdigit() and ch.isascii() else _SPOKEN.get(ch, ch))
    return _SPACE.sub(" ", "".join(out)).strip()


def spoken_body(body: str) -> str:
    """The body for the read-back: whole up to 45 words, else cut at a full stop (or word 40) with a count.

    Links and addresses become "a link" and "an address" here only; the text that is sent is unchanged.
    """
    words = _SPACE.sub(" ", _ADDRESS.sub("an address", _URL.sub("a link", body))).strip().split()
    if len(words) <= READ_BACK_WORDS:
        return " ".join(words)
    low, high = READ_BACK_CUT
    cut = next((i for i in range(high, low - 1, -1) if words[i - 1][-1] in ".!?"), high)
    return f"{' '.join(words[:cut])} ...and {len(words) - cut} more words"
