# Command router slots: spoken numbers, lengths of time, percentages and short free text.
# Part of arvex/intent.py (#1728).

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from .intent_base import MAX_SLOT_WORDS
from .intent_words import _word

# ------------------------------------------------------------------ slots

_NUMBERS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
            "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
            "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30,
            "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100}
_UNITS = {"second": 1, "sec": 1, "minute": 60, "min": 60, "hour": 3600, "hr": 3600}


def _number(words: list[str]) -> int | None:
    """"25", "twenty five" or "a hundred" as a number, else None."""
    if len(words) == 1 and words[0].isdigit():
        return int(words[0])
    if not words or any(w not in _NUMBERS for w in words):
        return None
    return sum(_NUMBERS[w] for w in words)


def parse_seconds(text: str) -> int | None:
    """A spoken length in seconds: "10 minutes", "ten minute", "an hour 30 minutes", "half hour". Else None."""
    words = [_word(w) for w in text.lower().split() if w not in ("and", "a", "an")]
    if words in (["half", "hour"], ["half", "hr"]):
        return 1800
    total, pending = 0, []
    for w in words:
        unit = _UNITS.get(w)
        if unit is None:
            pending.append(w)
            continue
        count = _number(pending) if pending else 1
        if count is None:
            return None
        total, pending = total + count * unit, []
    return total if total > 0 and not pending else None


def parse_percent(text: str) -> int | None:
    """"40", "forty percent" or "40 per cent" as 0 to 100, else None."""
    words = [w for w in text.lower().split() if w not in ("percent", "per", "cent")]
    n = _number(words)
    return n if n is not None and 0 <= n <= 100 else None


def _text_slot(text: str) -> str | None:
    words = re.sub(r"[^\w\s'-]", " ", text.lower()).split()
    return " ".join(words) if 0 < len(words) <= MAX_SLOT_WORDS else None


_SLOT_PARSERS: dict[str, Callable[[str], Any]] = {"seconds": parse_seconds, "percent": parse_percent}


def _slot_value(name: str, text: str) -> Any:
    return _SLOT_PARSERS.get(name, _text_slot)(text)
