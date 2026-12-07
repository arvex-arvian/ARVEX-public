"""Reading the owner's words for long-term memory: remember, forget, yes, no and secrets.

Split out of `arvex/memory.py` (#1731); `from arvex.memory import X` keeps working for the public names here.
"""

from __future__ import annotations

import re
from typing import Literal

_STOP_WORDS = frozenset(
    "a an and are as at be been but by can could did do does for from had has have he her his how i "
    "if in is it its me my of on or our she so that the their them they this to was we were what when "
    "where which who why will with would you your tell about please remember know".split()
)
_WORD = re.compile(r"[a-z0-9]+")
_SECRET = re.compile(
    r"pass(?:word|code|phrase)|\bpin\b|\bcvv\b|\bssn\b|api[ _-]?key|secret|token|private key|"
    r"card number|credit card|sk-[a-z0-9]|(?:\d[ -]?){13,}|[a-z0-9_\-]{24,}",
    re.IGNORECASE,
)
_GENERIC_RECALL = re.compile(r"what (?:do|did) you (?:remember|know)|remember about me|know about me", re.I)

_LEAD = (r"^(?:(?:hey|ok|okay|so|and|also|please|arvex|jarvis|could you|can you|would you|will you|"
         r"i want you to|i'd like you to|i need you to)[\s,]+)*")
# Only the owner's own spoken words count. "do you remember...", "I remember when..." and
# "I can't remember..." do not start with a command, so they do not match.
_REMEMBER = re.compile(
    _LEAD + r"(?:remember|don'?t forget|do not forget|make a note|take a note|keep in mind)\b", re.IGNORECASE)
_FORGET = re.compile(
    _LEAD + r"(?:(?:forget|delete|remove|erase)\s+(?:that|this|it|about|my|the|what)\b|"
    r"(?:don'?t|do not|stop)\s+remember(?:ing)?\s+(?:that|this|it|my|the)\b)", re.IGNORECASE)
_YES = re.compile(r"(?:yes|yeah|yep|yup|sure|ok|okay|do|go on|go ahead|please do|of course|absolutely|"
                  r"sure thing)(?:\s+(?:please|sir))?", re.IGNORECASE)
_NO = re.compile(r"(?:no|nope|nah|no thanks|no thank you|don'?t|do not|leave it|never ?mind)"
                 r"(?:\s+(?:please|sir|thanks))?", re.IGNORECASE)
_DO_IT = re.compile(r"(?:(?:yes|yeah|yep|sure|ok|okay)\s+)?(?:do it|go ahead|go on|please do)(?:\s+(?:please|sir))?",
                    re.IGNORECASE)
_CANCEL = re.compile(r"(?:stop|cancel|forget it)(?:\s+(?:please|sir|it))?", re.IGNORECASE)
# The shared answer to "shall I go ahead?" (#1963). The whole answer must match: an "ok" lead, one yes word, then
# at most two words from a fixed tail ("yes start", "ok yes please"). A bare "start" or a mix of yes and no
# ("yes no", "ok no") is neither, so the asker re-asks instead of guessing.
_CONFIRM_YES = re.compile(
    r"(?:(?:ok|okay)\s+)?(?:yes|yeah|yep|yup|sure|ok|okay|do|go on|go ahead|do it|please do|of course|absolutely|"
    r"sure thing)(?:\s+(?:start|please|sir|thanks|then|do it|go ahead|go on)){0,2}", re.IGNORECASE)
_NOT_NOW = re.compile(r"(?:no\s+)?(?:not now|not yet|don'?t do it|do not do it)(?:\s+(?:please|sir|thanks))?",
                      re.IGNORECASE)


_WIPE_CONFIRM = re.compile(
    r"yes\s+do\s+it(?:\s+(?:please|sir))?|yes\s+(?:please\s+)?(?:wipe|delete|forget)\s+(?:it|everything|them)",
    re.IGNORECASE)


def _plain(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s']", " ", text).split())


def is_wipe_confirm(text: str) -> bool:
    """Only "yes, do it" (or a close variant) confirms a wipe; a bare "yes", "ok" or "sure" does not."""
    return bool(_WIPE_CONFIRM.fullmatch(_plain(text)))


def is_remember_request(text: str) -> bool:
    return bool(_REMEMBER.search(_plain(text)))


def is_forget_request(text: str) -> bool:
    return bool(_FORGET.search(_plain(text)))


def is_yes(text: str) -> bool:
    return bool(_YES.fullmatch(_plain(text)))


def is_no(text: str) -> bool:
    return bool(_NO.fullmatch(_plain(text)))


def confirm_answer(text: str) -> Literal["yes", "no", "unclear"]:
    """The answer to "shall I go ahead?" (#48, #1963): "yes", "no", or "unclear" for anything else, including
    noise, a single unknown word and a mix of yes and no. Never a yes by default."""
    plain = _plain(text)
    if _CONFIRM_YES.fullmatch(plain) or _DO_IT.fullmatch(plain):
        return "yes"
    if _NO.fullmatch(plain) or _CANCEL.fullmatch(plain) or _NOT_NOW.fullmatch(plain):
        return "no"
    return "unclear"


def is_confirm_yes(text: str) -> bool:
    """A clear yes to "shall I go ahead?": "yes", "yes start", "yep", "go ahead", "ok yes" and so on."""
    return confirm_answer(text) == "yes"


def is_confirm_no(text: str) -> bool:
    """A clear no to "shall I go ahead?": is_no plus stop, cancel, forget it and not now (only for this question)."""
    return confirm_answer(text) == "no"


def looks_secret(text: str) -> bool:
    return bool(_SECRET.search(text))


def _words(text: str) -> set[str]:
    out = set()
    for word in _WORD.findall(text.lower().replace("'s", "")):
        if word not in _STOP_WORDS:
            out.add(word[:-1] if len(word) > 3 and word.endswith("s") else word)
    return out
