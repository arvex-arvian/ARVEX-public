"""Safety rules for phone calls (#1362): say it's an AI, hang up by voice, never record.

Rules 3, 5 and 6 of `docs/design/phone-calls.md`. Plain string checks with no audio, network or
Claude, and no import of the mic stack, so the call card, coach and bridge can use them later.
"""

from __future__ import annotations

import logging
import re

from ..config import _env_bool

log = logging.getLogger(__name__)

WAKE_PREFIX = r"(?:hey\s+)?(?:arvex|arvix|arvis)\b"  # same names as commands.stop_command
HANG_UP_PHRASES = frozenset({"hang up", "hang up the call", "end the call", "end call", "end this call",
                             "end the phone call", "stop the call"})
RECORDING_OFF_REPLY = "Call recording is off, and it stays off until you've checked the recording laws where you call."
RECORDING_SETTING = "ARVEX_CALL_RECORDING"

_NAME_OK = re.compile(r"[^\W\d_](?:[^\W\d_]|[ '’-])*")
_MAX_NAME = 40

_CALLS = r"(?:(?:my|the|our|this)\s)?(?:phone\s)?calls?"
_RECORDING_QUESTIONS = tuple(re.compile(p) for p in (
    rf"are {_CALLS} (?:being )?recorded",
    rf"is {_CALLS} (?:being )?recorded",
    r"is (?:the )?(?:phone )?call recording (?:on|off|enabled|disabled|turned on|switched on)",
    rf"(?:do|will|would) you record {_CALLS}",
))


def disclosure_line(owner_name: str) -> str:
    """The first thing ARVEX says on every call: that it is an AI assistant, and who it calls for.

    Raises ValueError for an empty or odd name (digits, symbols, over 40 characters), so no call can
    open without a proper disclosure.
    """
    name = owner_name.strip()
    if len(name) > _MAX_NAME or not _NAME_OK.fullmatch(name):
        raise ValueError("the owner name for a call must be plain letters, at most 40 characters")
    return f"Hi, I'm ARVEX, an AI assistant calling for {name}."


def opening_turn(owner_name: str, goal: str) -> str:
    """The opening line of a call: the disclosure first, then the goal as its own sentence."""
    goal = goal.strip()
    line = disclosure_line(owner_name)
    return f"{line} {goal}" if goal else line


def _plain(text: str) -> str:
    t = re.sub(r"[^\w\s]", " ", text.lower().replace("'", "").replace("’", ""))
    return " ".join(re.sub(r"\bplease\b", " ", t).split())


def is_hang_up(text: str, *, woke: bool = False) -> bool:
    """True when Dilshan asks ARVEX to end the call: "ARVEX, hang up", "ARVEX, end the call".

    The wake word is required, so the other side saying "hang up" never ends the call. `woke=True`
    means the wake word was already heard and stripped, so the rest alone is checked. Exact phrases
    only: a sentence that merely contains "hang up" is not one.
    """
    t = _plain(text)
    called = re.match(WAKE_PREFIX, t) is not None
    if not (called or woke):
        return False
    t = " ".join(re.sub(rf"^{WAKE_PREFIX}", " ", t).split())
    return t in HANG_UP_PHRASES


def is_recording_question(text: str) -> bool:
    """True for a short question about whether calls are recorded ("ARVEX, are calls recorded?").

    It must mention a call, so "are you recording" stays with meeting notes, and requests such as
    "record my calls" or longer questions go on to Claude.
    """
    t = " ".join(re.sub(rf"^{WAKE_PREFIX}", " ", _plain(text)).split())
    return any(p.fullmatch(t) for p in _RECORDING_QUESTIONS)


def recording_requested() -> bool:
    """What `ARVEX_CALL_RECORDING` asks for (default off). Only `recording_allowed` should use it."""
    return _env_bool(RECORDING_SETTING, False)


def recording_allowed(requested: bool | None = None) -> bool:
    """Whether a call may be recorded: always False until Dilshan has done the legal check (rule 6).

    `requested` is the setting (read from the environment when None). Asking for it logs one warning.
    """
    if requested is None:
        requested = recording_requested()
    if requested:
        log.warning("%s is on, but call recording is not allowed yet; calls are not recorded", RECORDING_SETTING)
    return False
