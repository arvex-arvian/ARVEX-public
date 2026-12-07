"""Screen nicknames from ARVEX_MONITOR_NAMES and finding a screen by a spoken word (#235).

Split out of `arvex/monitors.py` (#1731); `from arvex.monitors import X` keeps working for every name here.
"""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING

from .monitors_places import directions, screen_by_number

if TYPE_CHECKING:
    from .monitors import Monitor

log = logging.getLogger("arvex.monitors")  # the same logger name as before the split


def parse_names(text: str, monitors: list[Monitor]) -> dict[int, str]:
    """Nicknames from ARVEX_MONITOR_NAMES, such as "1:left,2:top,3:main,4:side" (#235).

    Bad entries (an unknown screen, a duplicate name or number, no colon, an empty or odd name) are left
    out with one log warning each, never an error. Names are kept lower case. A name that is spoken the same as
    an earlier one ("side" after "side-screen", see `plain_name`) counts as a repeat."""
    names: dict[int, str] = {}
    known = {m.number for m in monitors}
    for part in (p.strip() for p in re.split(r"[,;]", text or "") if p.strip()):
        number, sep, name = part.partition(":")
        number, name = number.strip(), " ".join(name.strip().lower().split())
        if not sep or not number.isdecimal() or not re.fullmatch(r"[a-z][a-z0-9 -]{0,19}", name):
            log.warning("ARVEX_MONITOR_NAMES: %r isn't like 2:top; skipped.", part)
        elif int(number) not in known:
            log.warning("ARVEX_MONITOR_NAMES: there is no screen %s; skipped.", number)
        elif int(number) in names or plain_name(name) in {plain_name(n) for n in names.values()}:
            log.warning("ARVEX_MONITOR_NAMES: %r repeats a screen or a name; skipped.", part)
        else:
            names[int(number)] = name
    return names


NO_SCREENS = "I can't see your screens from here."
SCREENS_SEEN = "I see "  # how which_screens() starts: a name or place fit no screen, or several, so nothing moved
_NAME_FILLER = re.compile(r"\b(?:the|my)\b")
_SCREEN_WORD = re.compile(r"\s*\b(?:screen|monitor|display)$")


def plain_name(text: str) -> str:
    """A spoken or configured screen name in one normal form: lower case, "-" as a space, no "the"/"my",
    and no trailing "screen"/"monitor"/"display" ("The Side-Screen" and "side" both give "side")."""
    t = " ".join(_NAME_FILLER.sub(" ", re.sub(r"[^\w\s]", " ", text.lower())).split())
    return _SCREEN_WORD.sub("", t) or t


def nicknames(text: str) -> set[str]:
    """The nicknames in ARVEX_MONITOR_NAMES in `plain_name` form, read without monitors and without logging,
    for a skill's match(). Whether each exists on the current layout is decided later, by `parse_names`."""
    return set(nickname_numbers(text))


def nickname_numbers(text: str) -> dict[str, int]:
    """{"tv": 5} for "5:tv": each well-formed nickname in ARVEX_MONITOR_NAMES (`plain_name` form) and its screen,
    whether or not that screen is plugged in now (#82). The first entry wins a repeated name, as in `parse_names`."""
    found: dict[str, int] = {}
    for part in re.split(r"[,;]", text or ""):
        number, sep, name = part.partition(":")
        name = " ".join(name.strip().lower().split())
        if sep and number.strip().isdecimal() and re.fullmatch(r"[a-z][a-z0-9 -]{0,19}", name):
            found.setdefault(plain_name(name), int(number))
    return found


def screen_label(m: Monitor, names: dict[int, str]) -> str:
    """"laptop" when the screen has a nickname, else "screen 2"."""
    return names.get(m.number) or f"screen {m.number}"


def which_screens(monitors: list[Monitor], names: dict[int, str]) -> str:
    """"I see laptop, main and screen 3.": what ARVEX says when a name or place fits no screen, or several."""
    if not monitors:
        return NO_SCREENS
    labels = [screen_label(m, names) for m in sorted(monitors, key=lambda m: m.number)]
    if len(labels) == 1:
        return f"{SCREENS_SEEN}{labels[0]}."
    return f"{SCREENS_SEEN}{', '.join(labels[:-1])} and {labels[-1]}."


def screen_by_name(monitors: list[Monitor], names: dict[int, str], word: str) -> Monitor | None:
    """The screen a spoken word means: its nickname ("side"), its position ("left", "top middle") or its
    number ("2"); None when nothing matches or more than one screen does. A nickname beats a position."""
    w = plain_name(word)
    if w.isdecimal():
        return screen_by_number(monitors, int(w))
    hits = [m for m in monitors if m.number in names and plain_name(names[m.number]) == w]
    if not hits:
        places = directions(monitors)
        hits = [m for m in monitors if places.get(m.number) == w or places.get(m.number, "").endswith(f" {w}")
                or places.get(m.number, "").startswith(f"{w} ")]
    return hits[0] if len(hits) == 1 else None
