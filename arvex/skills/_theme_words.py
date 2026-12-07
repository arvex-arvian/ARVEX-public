"""What a spoken theme command asks for (#1239), for the theme skill (`arvex/skills/theme.py`).

Strict on purpose: the sentence has to start with a theme name, a switching verb, "theme", "list" or "next" (after
the wake word), so "I like the blue and green theme" and "is the theme nice?" still go to Claude. The leading `_`
keeps skill discovery from importing this module as a skill.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from .. import themes
from . import strip_fillers

_EXTRA = ("can you", "could you", "will you", "would you", "for me", "now")
_MAX_WORDS = 10  # a longer sentence is for Claude
_QUESTION_STARTS = ("why", "what", "how", "when", "who", "which", "where", "is ", "are ", "does ", "did ", "do ",
                    "can ", "should ")
_THEME = r"(?:theme|themes|colours|colors|colour scheme|color scheme)"
_LIST = re.compile(rf"(?:(?:list|name|show me|tell me)(?: the| your| all| all the| all your| all of your)? "
                   rf"{_THEME}|(?:what|which) themes (?:do you have|have you got|are there|can you do)|"
                   rf"(?:change|switch) (?:your |the )?(?:theme|colours|colors))")
_NEXT = re.compile(r"(?:(?:change|switch|go)(?: to)? )?(?:the )?(?:next|another|a different|different) theme")
_OFF = re.compile(rf"(?:(?:switch|turn) (?:the |your )?(?:theme|colours|colors) off|"
                  rf"(?:switch|turn) off (?:the |your )?theme|theme off|no theme|(?:remove|clear) (?:the )?theme|"
                  rf"(?:(?:switch|change|go) (?:back )?to |go back to |back to |use )?(?:the |your |my )?"
                  rf"(?:default|normal|usual|original) {_THEME})")
_VERB = (r"(?:switch to|change to|change it to|go to|go back to|use|put on|try|set|apply|turn on|switch on|"
         r"give me|lets have|i want|make it)")
# A theme by name: "blue and green theme", "switch to the burgundy and gold theme", "use white and rose".
_SET = re.compile(rf"(?:(?P<verb>{_VERB}) )?(?:the |a |your )?(?P<name>[a-z ]+?)(?: (?P<word>{_THEME}))?(?: on)?")
# Never ours, even next to "theme": the opening music has its own command ("change the opening theme").
_VAGUE = frozenset(("new", "other", "this", "that", "my", "your", "nice", "cool", "good", "i", "it"))
_NOT_OURS = re.compile(r"\b(?:music|song|tune|sound|opening|intro|startup|jingle|lights?|face|voice)\b")


@dataclass(frozen=True)
class ThemeRequest:
    action: Literal["set", "off", "list", "next", "unknown"]
    key: str = ""  # "set": the theme's key ("blue-green")
    said: str = ""  # "unknown": the name heard, only when it is one or two plain words ("pink", "red and black")


def plain(text: str) -> str:
    """`text` lowercased, without punctuation, the wake word or "please", "&" read as "and"."""
    return strip_fillers(text.replace("&", " and ").replace("-", " ").replace("'", ""), _EXTRA)


def theme_command(text: str) -> ThemeRequest | None:
    """What a spoken theme command asks for, or None if `text` isn't one."""
    t = plain(text)
    if not t or len(t.split()) > _MAX_WORDS or _NOT_OURS.search(t):
        return None
    if _LIST.fullmatch(t):
        return ThemeRequest("list")
    if t.startswith(_QUESTION_STARTS):
        return None  # "which theme are you on" is answered by Claude from the selfstate line
    if _NEXT.fullmatch(t):
        return ThemeRequest("next")
    if _OFF.fullmatch(t):
        return ThemeRequest("off")
    found = _SET.fullmatch(t)
    if found is None:
        return None
    name = found["name"]
    theme = themes.find(name)
    if theme is not None and plain(theme.name) != name and not _is_alias(theme, name):
        theme = None  # "blue and green and red" names more than a theme
    if theme is not None and (found["verb"] or found["word"] or t == name):
        return ThemeRequest("set", theme.key)
    said = _echo(name)
    # "pink theme" or "switch to the dark theme"; never "I like the blue and green theme"
    if theme is None and found["word"] and found["word"].startswith("theme") and (found["verb"] or said):
        return ThemeRequest("unknown", said=said)
    return None


def _is_alias(theme: themes.Theme, name: str) -> bool:
    return name in {plain(n) for n in (theme.name, theme.key, *theme.words)}


def _echo(name: str) -> str:
    """The unknown name to say back: only one or two plain words, never a longer sentence."""
    words = [w for w in name.split() if w != "and"]
    if not 1 <= len(words) <= 2 or _VAGUE.intersection(words):
        return ""
    return name
