"""The windows skill's fixed lines, phrase patterns and small helpers (split out of windows.py, #1746)."""

from __future__ import annotations

import re

from ..apps import App
from ..focus import front_is
from ..monitors import NO_SCREENS, SCREENS_SEEN, Monitor, screen_label
from ..winman import Rect, Window

ASK_WINDOW = 60.0  # seconds "Want me to open it?" and "Chrome or Chromium?" stay open
ACTIONS = ("focus", "minimise", "maximise", "restore", "left", "right", "clear_desktop", "restore_desktop",
           "to_screen", "where")
ONE_SCREEN = "I only see one screen."
NO_SCREEN_THAT_WAY = "There's no screen that way."
NOTHING_IN_FRONT = "There's no window to move."
NOTHING_BACK = "Nothing to bring back."
NOTHING_TO_CLEAR = "The desktop is already clear."
DIDNT_WORK = "Windows didn't let me move that one."
PAUSED = "My tools are paused, so I've left it alone."
SWITCHED_OFF = "Arranging windows is switched off."
NO_GATE = "I can't do that just now."
_NOT_MOVED = (NO_SCREENS, ONE_SCREEN, NO_SCREEN_THAT_WAY, NOTHING_IN_FRONT, DIDNT_WORK)  # ok=False in the action log

_FILLER = re.compile(r"\b(?:hey|arvex|arvix|arvis|please|can you|could you|will you|would you|for me|now|the|my)\b")
_THIS = {"", "it", "this", "that", "this window", "that window", "the window", "this one", "that one"}
_CLEAR = re.compile(r"(?:minimi[sz]e|hide) (?:everything|all(?: (?:of )?(?:them|windows|the windows))?|all apps)"
                    r"|show (?:me )?desktop|clear desktop|go to desktop")
_BACK = re.compile(r"(?:bring|put) (?:them|everything|all|windows|it all) back|bring back (?:everything|windows|them)"
                   r"|restore (?:everything|all|windows|all windows)|windows back")
_FOCUS = re.compile(r"(?:switch to|bring up|jump to) (.+)")
# "Go to settings", "show me the weather" are usually something else: claimed only when that app has a window open.
_FOCUS_OPEN = re.compile(r"(?:go to|show me) (.+)")
_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
            "first": 1, "second": 2, "third": 3, "fourth": 4}
_TO_SCREEN = re.compile(r"(?:move|put|send|take|throw)(?: (.*?))? (?:to|on|onto) "
                        r"(?:(?:screen|monitor|display) (\w+)|(.+?) (?:screen|monitor|display))")
# "move this to the laptop": a bare nickname with no screen word, claimed only for a configured nickname.
_TO_NICKNAME = re.compile(r"(?:move|put|send|take|throw)(?: (.*?))? (?:to|on|onto) (.+)")
_PLACE_WORDS = {"left", "right", "middle", "top", "bottom"}  # "top middle", "bottom left" ... (monitors.directions)
_SCREEN_ARG = re.compile(r"[a-z0-9 -]{1,30}")  # what the tool's `screen` may hold; anything else is never spoken back
# "throw this left" always moves a screen; "send/move/put this left screen" does too, and "send/move this up/down"
# (there is no half to snap to). Plain "send this left" and "put Chrome on the left" stay a half snap (_SNAP).
_THIS_WORDS = r"(?:this|it|that|this window|that window|this one|that one)"
_THROW = re.compile(rf"throw {_THIS_WORDS}(?: to)? (left|right|up|down)(?: (?:screen|monitor|display))?"
                    rf"|(?:send|move|put) {_THIS_WORDS}(?: to| on)? (left|right|up|down) (?:screen|monitor|display)"
                    rf"|(?:send|move) {_THIS_WORDS}(?: to)? (up|down)")
_WHICH = re.compile(r"(?:which|what) (?:screen|monitor|display) (?:is|s) (.+?)(?: on)?")
_WHERE = re.compile(r"where (?:is|s) (.+)")  # claimed only when that app has a window open
_ONE = re.compile(r"(minimi[sz]e|maximi[sz]e|restore|hide) ?(.*)")
_SNAP = re.compile(r"(?:put|move|snap|send) ?(.*?) (?:on |to )?(?:the )?(left|right)(?: half| side)?(?: of screen)?"
                   r"|snap (left|right)")


def _plain(text: str) -> str:
    t = re.sub(r"[^\w\s]", " ", text.lower())
    return " ".join(_FILLER.sub(" ", t).split())


def _moved_nothing(said: str) -> bool:
    """Whether a screen move's reply means nothing moved: a fixed line, or "I see laptop and main." (which_screens)."""
    return said in _NOT_MOVED or said.startswith(SCREENS_SEEN)


def _no_names(monitors: list[Monitor]) -> dict[int, str]:
    """No screen nicknames: what a Desk uses unless it is given ARVEX_MONITOR_NAMES."""
    return {}


def pick_window(windows: list[Window], app: App) -> Window | None:
    """The app's most recently used window (the first in z-order), never one of ARVEX's own."""
    return next((w for w in windows if not w.own and front_is(app, w.exe)), None)


def _rect_of(m: Monitor) -> dict:
    return {"x": m.x, "y": m.y, "width": m.width, "height": m.height}


def _area(m: Monitor) -> Rect:
    return Rect(m.x, m.y, m.x + m.width, m.y + m.height)


def _direction_word(direction: tuple[float, float]) -> str:
    """The nearest of left, right, up, down, for the gate's args and audit log only: the move uses the vector."""
    dx, dy = direction
    return ("right" if dx > 0 else "left") if abs(dx) >= abs(dy) else ("down" if dy > 0 else "up")


def _on(m: Monitor, names: dict[int, str]) -> str:
    """"the laptop" for a screen with a nickname, else "screen 2"."""
    return f"the {names[m.number]}" if m.number in names else screen_label(m, names)


def _screen(word: str) -> int | str | None:
    if word in ("next", "other"):
        return "next"
    if word.isdecimal():
        return int(word) if 0 < int(word) < 10 else None
    return _NUMBERS.get(word)


def _screen_arg(word: str) -> int | str:
    """What Desk.to_screen takes: a number or "next" as before, else the spoken nickname or place as it is."""
    return _screen(word) or word
