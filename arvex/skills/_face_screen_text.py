"""The face_screen skill's words: what it says and the phrases it knows (split out of face_screen.py, #1964).

The leading `_` keeps `discover()` from importing this module as a skill.
"""

from __future__ import annotations

import re

from ..monitors import plain_name
from . import strip_fillers

TV_NAME = "tv"  # the nickname, in ARVEX_MONITOR_NAMES or spoken, of the screen "the TV" means
SAID_TV_ALREADY = "I'm already on the TV."
SAID_ON_TV = "I'm on the TV."
SAID_TV_UNKNOWN = "I don't know which screen is the TV. Say 'screen 5 is the TV' first."
SAID_TV_MISSING = "I can't see the TV. Plug in the cable or press Windows K to connect it, then ask me again."
SAID_NO_SCREENS = "I can't see your screens from here."
SAID_ROUTE_FACE = "While the wake show is on, its route decides which screen my face is on."

_NUMBERS = {w: n for n, w in enumerate("one two three four five six seven eight nine".split(), start=1)}
_N = r"([1-9]|" + "|".join(_NUMBERS) + ")"
_SCREEN = r"(?:screen|display|monitor)"
_MOVE = re.compile(rf"(?:move|go|switch|come)(?: your face| the face| yourself)?(?: over)? to {_SCREEN} {_N}"
                   rf"|(?:put|show|open) (?:your face|the face|yourself) on {_SCREEN} {_N}")
_WHICH = re.compile(rf"which {_SCREEN} are you on|where are you on (?:my |the )?{_SCREEN}s"
                    rf"|which {_SCREEN} is (?:your face|the face) on")
_TV = r"(?:the |my )?(?:tv|t v|telly|television)(?: screen)?"
_TO_TV = re.compile(rf"(?:move|go|switch|come)(?: your face| the face| yourself)?(?: over)? to {_TV}"
                    rf"|(?:put|show|open) (?:your face|the face|yourself) on {_TV}")
_NAME_TV = re.compile(rf"{_SCREEN} {_N} is {_TV}|{_TV} is {_SCREEN} {_N}")
_PLACE_WORDS = {"left", "right", "middle", "top", "bottom"}  # "top middle", "bottom left" ... (monitors.directions)
_SLOT = r"([a-z][a-z0-9 -]{0,30}?)"
_TO_PLACE = re.compile(rf"(?:move|go|switch|come)(?: your face| the face| yourself)?(?: over)? to {_SLOT}"
                       rf"|(?:put|show|open) (?:your face|the face|yourself) on {_SLOT}"
                       rf"|(?:your |the )?face on {_SLOT}")
_ENDS_IN_SCREEN = re.compile(rf"\b{_SCREEN}$")
BACK = re.compile(rf"come back(?: here| from {_TV})?|go back to your (?:own |old |usual )?{_SCREEN}"
                  rf"|come off {_TV}")


def plain(text: str) -> str:
    return strip_fillers(text.replace("'", ""), ("can you", "could you", "will you", "would you", "for me", "now"))


def _place(slot: str, names: set[str]) -> str | None:
    """The screen word in "the top screen" or "the laptop" (`plain_name` form), or None when it isn't one:
    a place ("top", "bottom left") needs the word "screen" after it, a configured nickname does not."""
    word = plain_name(slot)
    if word in names:
        return word
    places = word.split()
    if _ENDS_IN_SCREEN.search(slot) and 1 <= len(places) <= 2 and set(places) <= _PLACE_WORDS:
        return word
    return None


def _number(m: re.Match[str]) -> int:
    word = next(g for g in m.groups() if g)
    return int(word) if word.isdigit() else _NUMBERS[word]


def request_in(t: str, names: set[str]) -> str | tuple[str, int] | tuple[str, str] | None:
    """What a `plain` phrase asks for, apart from "come back": "which", "tv", ("move", 2), ("name_tv", 5) or
    ("place", "top"). `names` are the nicknames that may be said without the word "screen"."""
    if _WHICH.fullmatch(t):
        return "which"
    if m := _MOVE.fullmatch(t):
        return ("move", _number(m))
    if _TO_TV.fullmatch(t):  # before the places, so "the TV" is never read as a nickname
        return "tv"
    if m := _NAME_TV.fullmatch(t):
        return ("name_tv", _number(m))
    if (m := _TO_PLACE.fullmatch(t)) and (word := _place(next(g for g in m.groups() if g), names)):
        return ("place", word)
    return None
