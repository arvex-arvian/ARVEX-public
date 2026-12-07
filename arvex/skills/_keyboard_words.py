"""The keyboard skill's words and checks (pure, no I/O). Split from keyboard.py (#1748)."""

from __future__ import annotations

import re
import unicodedata

from ._keyboard_text import _NUMBERS, _WORDS, MAX_CHARS, MODS, NAMED
from ._keyboard_types import Combo


def clean_text(text) -> str | None:
    """`text` with line breaks, tabs and other control characters taken out; None if over MAX_CHARS.

    A line break or tab becomes a space so words don't join; typing can never press Enter or Tab.
    """
    if not isinstance(text, str):
        return None
    out = []
    for ch in text:
        cat = unicodedata.category(ch)
        if ch in "\r\n\t" or cat in ("Zl", "Zp"):
            out.append(" ")
        elif cat not in ("Cc", "Cs"):
            out.append(ch)
    cleaned = "".join(out)
    return None if len(cleaned) > MAX_CHARS else cleaned


def parse_combo(text) -> Combo | None:
    """A Combo from "ctrl+s", "Control S." or "f five"; None for anything outside the allow-list."""
    if not isinstance(text, str):
        return None
    t = re.sub(r"[+\-,.!?]", " ", text.casefold())
    t = re.sub(r"\bf\s+(\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\b",
               lambda m: "f" + _NUMBERS.get(m.group(1), m.group(1)), t)
    t = re.sub(r"\bpage\s+(up|down)\b", r"page\1", t)
    tokens = [w for w in (_WORDS.get(w, w) for w in t.split() if w not in ("plus", "and", "the", "key")) if w]
    if not tokens or len(tokens) > 4:
        return None
    key, mods = tokens[-1], tokens[:-1]
    if len(set(mods)) != len(mods) or any(m not in MODS for m in mods):  # Win, Ctrl+Alt+Del and the like
        return None
    if mods and key in _NUMBERS and len(key) > 2:  # "control one"
        key = _NUMBERS[key]
    if key in NAMED:
        ok = not mods or (mods == ["shift"] and key == "tab")
    elif re.fullmatch(r"[a-z0-9]|f(?:[1-9]|1[0-2])", key):
        ok = bool(mods)
    else:
        ok = False
    if not ok or (set(mods) == {"alt"} and key == "f4"):
        return None
    return Combo(frozenset(mods), key)


_TYPE = re.compile(r"(?:arvex[,\s]+)?type(\s*[:,]\s*|\s+)(\S.*)", re.I | re.S)
_PRESS_CMD = re.compile(r"(?:arvex[,\s]+)?press\s+(\S.*)", re.I | re.S)
