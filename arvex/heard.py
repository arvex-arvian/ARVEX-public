"""'Did you mean ...?': what to do when speech to text isn't sure what it heard (#680).

Pure logic, with no audio and no Claude: `judge` says whether to act, ask or answer a plain question,
`read_answer` understands the reply, and `CheckSetting` is the saved threshold. The turn loop that
uses them is `Assistant._check_heard`; the voice commands are the `heard_check` skill.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from enum import Enum
from typing import Any, Literal

# The saved setting moved to heard_setting.py (#1733); re-exported so `from arvex.heard import ...` keeps working.
from .heard_setting import DEFAULT_MIN_CONFIDENCE, HIGHEST, LOWEST, SAVED_FILE, STEP, CheckSetting  # noqa: F401

log = logging.getLogger(__name__)

MAX_PROMPTS = 2  # read-backs and "yes or no?" together, per activation: it never loops

READBACK = "Did you mean: {text}?"
ASK_AGAIN = "Sorry, sir. Was that a yes or a no?"
CANCELLED = "Okay, I won't."
LEFT_ALONE = "I'll leave it, then."
I_HEARD = "I heard: {text}."
NOT_CAUGHT = "Sorry, I didn't catch that."  # instead of reading back noise (#916)
SAY_AGAIN = "Sorry, I didn't catch that. Say it again?"  # the first time, when ARVEX can listen once more (#916)


class Verdict(Enum):
    ACT = "act"
    ASK = "ask"
    QUESTION = "question"
    UNCLEAR = "unclear"  # noise or a Whisper filler: say so, never read it back (#916)


_QUESTION_OPENERS = ("what", "who", "when", "how", "why", "is", "are", "do", "can")
ACTION_WORDS = frozenset({
    "send", "delete", "remove", "open", "file", "buy", "type", "close", "call", "message", "email", "text",
    "run", "start", "launch", "turn", "set", "save", "write", "create", "play", "shut", "install", "uninstall",
    "order", "pay", "post", "forward", "reply", "kill", "stop", "cancel", "move", "rename", "copy", "paste",
    "press", "click", "restart", "shutdown", "lock", "sleep", "forget", "remember", "book", "schedule",
    "pair", "unpair", "connect", "disconnect", "mute", "unmute", "volume", "show", "hide", "switch", "change",
    "record", "upload", "publish", "enable", "disable", "approve", "drop", "skip", "make", "add",
})
_PUNCT = re.compile(r"[^\w\s]")
_FILLERS = frozenset({"arvex", "arvix", "arvis", "sir", "please", "um", "uh", "oh", "well"})


def _words(text: str) -> list[str]:
    return _PUNCT.sub(" ", text.lower().replace("'", "").replace("’", "")).split()


def looks_like_question(text: str) -> bool:
    """A plain question: opens with what, who, when, how, why, is, are, do or can, and asks for no action."""
    opener = re.match(r"[a-z]+", text.strip().lower())  # "what's" opens with "what"
    return bool(opener) and opener[0] in _QUESTION_OPENERS and not ACTION_WORDS.intersection(_words(text))


# What Whisper writes on noise, breath or the TV when it isn't sure: never worth reading back (#916).
_HALLUCINATIONS = frozenset({
    "you", "thank you", "thanks", "thank you very much", "thanks for watching", "thank you for watching", "bye",
    "okay", "ok", "so", "hmm", "mm", "huh", "yeah", "aye", "oh", "ah", "the", "i", "a", "and", "music",
})


def is_junk(text: str) -> bool:
    """Noise, not a request: no letters, only fillers, a known Whisper filler phrase, or one word repeated
    ("aye, aye, aye")."""
    words = _words(text)
    if not words:
        return True
    plain = " ".join(words)
    if plain in _HALLUCINATIONS or all(w in _FILLERS or w in _HALLUCINATIONS for w in words):
        return True
    return len(words) >= 2 and len(set(words)) == 1


def judge(text: str, confidence: float | None, setting: CheckSetting | None) -> Verdict:
    """Act as usual, ask "did you mean", answer while saying what was heard, or say it wasn't caught.

    No confidence (typed text, a phone, a transcriber that doesn't score) is never checked. Below the bar:
    noise is UNCLEAR; a sentence that asks for no action (a question or plain chat) is answered at once with
    only SAFE tools, saying what was heard; only an action is read back first (#919).
    """
    if setting is None or not setting.active or confidence is None or confidence >= setting.min_confidence:
        return Verdict.ACT
    if is_junk(text):
        return Verdict.UNCLEAR
    if looks_like_question(text) or not ACTION_WORDS.intersection(_words(text)):
        return Verdict.QUESTION
    return Verdict.ASK


def clear_yes(confidence: float | None, setting: CheckSetting | None) -> bool:
    """Whether a "yes" to a read-back counts. The answer is a closed set of words that read_answer matched
    whole, so it needs less than a free sentence: the lowest bar at the default level, raised with "check with
    me more often" (#919)."""
    if setting is None or not setting.active or confidence is None:
        return True
    bar = round(LOWEST + max(0.0, setting.min_confidence - DEFAULT_MIN_CONFIDENCE), 2)
    return confidence >= min(bar, setting.min_confidence)


def spoken(text: str) -> str:
    """The sentence as it is read back: no trailing full stop, question mark or comma."""
    return text.strip().rstrip(" .!?,;").strip()


_YES = frozenset({"yes", "yeah", "yep", "yup", "correct", "thats right", "right", "do it", "go ahead",
                  "yes do it", "thats it", "yes go ahead", "yes thats right", "yes correct"})
_NO = frozenset({"no", "nope", "cancel", "never mind", "nevermind", "dont", "leave it", "forget it",
                 "no thanks", "stop", "no dont", "no cancel", "no never mind", "no nevermind", "no leave it",
                 "no forget it"})
# `rest` starts at a word character, so the non-word run before it can only be split one way:
# no slow backtracking on a long run of spaces or punctuation (CodeQL polynomial-redos).
_SAID = re.compile(r"^\W*(?:no\W+)?i\s+(?:said|meant)\W+(?P<rest>\w.*)$", re.IGNORECASE | re.DOTALL)
_NO_THEN = re.compile(r"^\W*no\W+(?P<rest>\w.*)$", re.IGNORECASE | re.DOTALL)


def _plain(text: str) -> str:
    return " ".join(w for w in _words(text) if w not in _FILLERS)


def read_answer(text: str) -> tuple[Literal["yes", "no", "new"], str]:
    """Is `text` a yes, a no, or a new request (returned as the second part, ready to use)?

    The whole sentence has to be a yes-phrase to count as yes: "yes, and email Mum too" is a new request,
    so a yes only ever runs the exact sentence that was read back.
    """
    plain = _plain(text)
    if plain in _YES:
        return "yes", ""
    if plain in _NO:
        return "no", ""
    said = _SAID.match(text)
    if said and _plain(said["rest"]):
        return "new", said["rest"].strip()
    no_then = _NO_THEN.match(text)
    if no_then and _plain(no_then["rest"]) and _plain(no_then["rest"]) not in _NO:
        return "new", no_then["rest"].strip()
    return "new", text.strip()


_TRAILING_NOT = re.compile(r"[,;]?\s+not\s+.+$", re.IGNORECASE | re.DOTALL)


def said_instead(text: str) -> str | None:
    """What the user says they meant, if `text` is a correction: "no, Y", "no, I said Y", "I said Y, not X".

    None for a bare "no", a "no" followed by another no-phrase, or anything that isn't a correction.
    """
    if _plain(text) in _NO | _YES:
        return None
    said = _SAID.match(text)
    if said:
        rest = _TRAILING_NOT.sub("", said["rest"].strip()).strip()
        return rest if _words(rest) else None
    no_then = _NO_THEN.match(text)
    if no_then and _words(no_then["rest"]) and _plain(no_then["rest"]) not in _NO | _YES:
        return no_then["rest"].strip()  # not _plain: "ARVEX" alone is a filler there, but a fine thing to have meant
    return None


@dataclass(frozen=True)
class Checked:
    """A sentence that may go on to run, and any limits on this one turn."""

    text: str
    safe_only: bool = False  # only SAFE tools may run, and no local command
    prefix: str = ""  # spoken before the answer ("I heard: ...")
    speaker: Any = None  # arvex.voiceid.SpeakerCheck of a spoken correction: the voice lock judges that voice
