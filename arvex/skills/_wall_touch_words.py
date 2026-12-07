"""What the wall touchscreen (#1946) hears and says: "calibrate the wall", "turn wall touch on", "wall touch off" and
"is wall touch on?". Whole-sentence matches only, so a question about it or a wall light never switches it."""

from __future__ import annotations

import re

from . import strip_fillers

DISABLED = "The wall touchscreen is turned off in my settings. Set ARVEX_WALL_TOUCH to true to use it."
NEEDS_AIR = "Turn air control on first, then say calibrate the wall."
STARTED = "Calibrating. Pinch on each corner of the wall when I show it: top left first."
ON = "Wall touch on."
ALREADY_ON = "Wall touch is already on."
NOT_CALIBRATED = "Wall touch isn't set up yet. Say calibrate the wall and I'll walk you through it."
SCREEN_GONE = "The screen I calibrated for isn't connected now. Say calibrate the wall to set it up again."
OFF = "Wall touch off. Air control is back to the normal mouse."
NOT_ON = "Wall touch isn't on."
IS_ON = "Yes, wall touch is on."
IS_CALIBRATING = "I'm calibrating it now."
IS_OFF = "No, wall touch is off."
IS_NOT_SET_UP = "No, and it isn't set up yet."

_EXTRA = ("can you", "could you", "will you", "would you", "for me", "now")
_WALL = r"(?:the )?wall(?: touch ?screen| screen| touch)?"
_TOUCH = r"(?:the )?wall (?:touch ?screen|screen|touch)"  # never a bare "wall": "turn the wall on" may be a light
_CALIBRATE = re.compile(rf"(?:re)?calibrate {_WALL}|set up {_WALL}|{_WALL} calibrate")
_ON = re.compile(rf"(?:start|enable) {_TOUCH}|{_TOUCH} on|(?:turn|switch) {_TOUCH} on|(?:turn|switch) on {_TOUCH}")
_OFF = re.compile(rf"(?:stop|end) {_WALL}|{_WALL} off|turn {_WALL} off")
_ASK = re.compile(rf"is {_TOUCH} (?:on|off|running|calibrated|set up)")


def match_wall(text: str) -> str | None:
    """"calibrate", "on", "off" or "ask", or None."""
    t = strip_fillers(text, _EXTRA)
    for request, pattern in (("calibrate", _CALIBRATE), ("on", _ON), ("off", _OFF), ("ask", _ASK)):
        if pattern.fullmatch(t):
            return request
    return None
