"""The spoken screens command: "all", "single" or "off". Moved from screens.py (#1729)."""

from __future__ import annotations

import re

_SCREEN = r"(?:screens?|monitors?|displays?)"
_MANY = rf"(?:the |my )?(?:all|every|each|both|other|extra)(?: of)?(?: the| my)? {_SCREEN}"
_SINGLE = (
    rf"(?:(?:use|go to|go back to|switch to|back to|go|stay on) )?(?:a |the |my )?(?:single|one|1|main) {_SCREEN}",
    rf"(?:close|hide|turn off|switch off|clear|remove|shut) (?:{_MANY}|(?:the |my )?(?:side )?{_SCREEN})",
    rf"{_MANY} off",
)
_EVERY = rf"(?:the |my )?(?:all|every|each)(?: of)?(?: the| my| your)? {_SCREEN}"
_OFF = (  # every screen, the face too: "close all screens", "turn off all the screens", "all screens off"
    rf"(?:close|hide|turn off|switch off|shut|shut down|shut off) {_EVERY}",
    rf"{_EVERY} off",
)
_ALL = (
    rf"(?:(?:use|go across|go on|switch to|open|turn on|switch on|bring back|wake up|light up|start|show) )?"
    rf"{_MANY}(?: on| back on| back)?",
    rf"(?:make|turn|black out|blank) {_MANY}(?: black| dark)?",
)
_QUESTION_STARTS = ("why", "what", "how", "when", "who", "which", "where", "is ", "are ", "does ", "did ", "do ")
_MAX_WORDS = 10


def screens_command(text: str) -> str | None:
    """"all", "single" or "off" for a spoken request about the screens, else None.

    "Use all screens" and "all screens on" give "all"; "single screen", "just one screen" and
    "close the other screens" give "single"; "close all screens" gives "off" (every screen, the
    face too, while ARVEX keeps listening). "Move to screen 2" and questions go elsewhere.
    """
    t = re.sub(r"[^\w\s]", " ", text.lower().replace("'", ""))
    t = re.sub(r"^\s*(hey\s+|ok\s+|okay\s+)?(arvex|arvix|arvis)\b", " ", t)
    t = re.sub(r"\b(please|can you|could you|will you|would you|now|for me)\b", " ", t)
    t = " ".join(t.split())
    if not t or len(t.split()) > _MAX_WORDS or t.startswith(_QUESTION_STARTS):
        return None
    t = re.sub(r"\b(only|just|again|mode|too)\b", " ", t)
    t = " ".join(t.split())
    # The whole request must be about the screens, so "open YouTube on the other screen" goes to Claude.
    if any(re.fullmatch(p, t) for p in _OFF):
        return "off"
    if any(re.fullmatch(p, t) for p in _SINGLE):
        return "single"
    if any(re.fullmatch(p, t) for p in _ALL):
        return "all"
    return None
