"""A call script's parts: the request, the script, number checks, the read-back and Claude's reply (#1360).

Moved from `script.py` (#1737). The number is checked here before Claude is called, never sent to Claude, and a
reply holding a run of 6 or more digits is rejected.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from ..text import clean_for_speech
from .script_text import (
    _DIGIT_RUN,
    _NUMBER_JOINERS,
    _PAYING,
    DISCLOSURE,
    MAX_DESCRIBE_WORDS,
    MAX_DIGITS,
    MAX_GOAL_WORDS,
    MAX_ITEMS,
    MAX_WORDS,
    MIN_DIGITS,
    PAY_ANYTHING,
    SAID_BAD_NUMBER,
    SAID_FAILED,
    SAID_NO_NAME,
    SAID_NO_NUMBER,
    SAID_WONT_PAY,
)


@dataclass(frozen=True)
class CallRequest:
    name: str
    number: str
    goal: str
    limits: tuple[str, ...] = ()


@dataclass(frozen=True)
class CallScript:
    id: str  # new for every version; an approval belongs to one id
    version: int  # 1..MAX_VERSIONS
    name: str
    number: str  # copied from the CallRequest by code, never by Claude
    goal: str
    limits: tuple[str, ...]
    refuse: tuple[str, ...]
    opening: str  # DISCLOSURE, then Claude's one line


class ScriptError(Exception):
    """No script: `line` is the one sentence ARVEX says, with no reason from Claude or the network in it."""

    def __init__(self, line: str) -> None:
        super().__init__(line)
        self.line = line


def has_digit_run(text: str) -> bool:
    return bool(_DIGIT_RUN.search(text or ""))


def check_number(req: CallRequest) -> str | None:
    """The line to say when the request can't have a script (no name, no number, a broken number), else None."""
    if not req.name.strip():
        return SAID_NO_NAME
    if not req.number.strip():
        return SAID_NO_NUMBER.format(name=req.name.strip())
    digits = _NUMBER_JOINERS.sub("", req.number.strip())
    if digits.startswith("+"):
        digits = digits[1:]
    if not re.fullmatch(r"[0-9]+", digits) or not MIN_DIGITS <= len(digits) <= MAX_DIGITS:
        return SAID_BAD_NUMBER
    return None


def spoken_digits(number: str) -> str:
    """The number as numerals, with a comma between groups so the voice pauses: "0 7 7 0 0, 9 0 0, 1 2 3".

    A UK mobile (07 and 11 digits) goes 5-3-3, +44 is "plus 4 4", and anything else goes in threes."""
    text = number.strip()
    digits = re.sub(r"[^0-9]", "", text)
    head = ""
    if text.startswith("+"):
        head = "plus"
        if digits.startswith("44"):
            head, digits = "plus 4 4,", digits[2:]
    if not head and len(digits) == 11 and digits.startswith("07"):
        groups = [digits[:5], digits[5:8], digits[8:]]
    else:
        groups = [digits[i:i + 3] for i in range(0, len(digits), 3)]
        if len(groups) > 1 and len(groups[-1]) == 1:  # never a lone digit at the end
            groups[-2:] = [groups[-2] + groups[-1]]
    body = ", ".join(" ".join(group) for group in groups)
    return f"{head} {body}".strip()


def read_back(script: CallScript, budget: int = MAX_DESCRIBE_WORDS) -> str:
    """The spoken question before "Shall I go ahead?": always the number and the goal, then the limits, then the
    no-paying sentence. Whole parts are dropped from the end so the confirmer never has to cut it."""
    base = f"Calling {script.name} on {spoken_digits(script.number)}, to {script.goal}"
    for n in range(len(script.limits), -1, -1):
        text = base + "".join(f", {limit}" for limit in script.limits[:n]) + "."
        if n == len(script.limits) and len(f"{text} {SAID_WONT_PAY}".split()) <= budget:
            return f"{text} {SAID_WONT_PAY}"
        if len(text.split()) <= budget:
            return text
    return base + "."


def _data(text: str) -> str:
    """Request text as data in a tag: no < or > to close it, and no phone number for Claude to see."""
    text = " ".join(str(text).split()).replace("<", "&lt;").replace(">", "&gt;")
    return _DIGIT_RUN.sub("a number", text)


def _line(opening: str) -> str:
    return opening[len(DISCLOSURE):].strip() if opening.startswith(DISCLOSURE) else opening


def user_message(req: CallRequest, edit: str | None = None, previous: CallScript | None = None) -> str:
    limits = "; ".join(_data(limit) for limit in req.limits) or "none given"
    parts = [f"<request>\nCalling: {_data(req.name)}\nGoal: {_data(req.goal)}\nLimits: {limits}\n</request>"]
    if edit is not None and previous is not None:
        earlier = {"goal": previous.goal, "limits": list(previous.limits), "refuse": list(previous.refuse),
                   "opening": _line(previous.opening)}
        parts.append(f"<previous>{_data(json.dumps(earlier))}</previous>")
        parts.append(f"<change>{_data(edit)}</change>")
    return "\n".join(parts)


def _phrase(value: Any) -> str:
    if not isinstance(value, str):
        raise ScriptError(SAID_FAILED)
    return clean_for_speech(value).strip()


def _phrases(value: Any) -> list[str]:
    if not isinstance(value, list):
        raise ScriptError(SAID_FAILED)
    return [p for p in (_phrase(v).rstrip(".") for v in value) if p]


def parse_reply(text: str) -> tuple[str, tuple[str, ...], tuple[str, ...], str]:
    """(goal, limits, refuse, opening line) from Claude's JSON. Anything off raises ScriptError(SAID_FAILED)."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ScriptError(SAID_FAILED)
    try:
        data = json.loads(text[start:end + 1])
    except ValueError:
        raise ScriptError(SAID_FAILED) from None
    if not isinstance(data, dict):
        raise ScriptError(SAID_FAILED)
    goal = re.sub(r"(?i)^to\s+", "", _phrase(data.get("goal"))).rstrip(".")
    opening = _phrase(data.get("opening"))
    limits = _phrases(data.get("limits", []))[:MAX_ITEMS]
    refuse = _phrases(data.get("refuse", []))
    if not any(_PAYING.search(r) for r in refuse):  # the read-back promises it, so code makes sure of it
        refuse.insert(0, PAY_ANYTHING)
    refuse = refuse[:MAX_ITEMS]
    fields = [goal, opening, *limits, *refuse]
    if not goal or not opening or len(goal.split()) > MAX_GOAL_WORDS:
        raise ScriptError(SAID_FAILED)
    if any(has_digit_run(f) for f in fields) or sum(len(f.split()) for f in fields) > MAX_WORDS:
        raise ScriptError(SAID_FAILED)
    return goal, tuple(limits), tuple(refuse), opening
