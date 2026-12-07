"""What the hourly time skill hears and says (#794): its commands and the line spoken at the hour.

Moved out of `hourly.py` (#1752); `from arvex.skills.hourly import X` still works for every name here.
"""

from __future__ import annotations

import re
from datetime import datetime

SAID_ON = "I'll tell you the time on the hour."
SAID_OFF = "No more hourly time."
SAID_STATUS_ON = "Yes, on the hour."
SAID_STATUS_OFF = "No, it's off."

_HOURS = ("twelve", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven")
_LEADING = re.compile(r"^(?:(?:hey|ok|okay|arvex|arvix|arvis|please|can you|could you|will you|would you)\s+)+")
_TRAILING = re.compile(r"(?:\s+(?:please|for me|now|again|arvex))+$")
_HOUR = r"(?:the |each |every )?hours?"
_CHIME = r"(?:the )?hourly (?:chimes?|time)"
_ON = re.compile(rf"(?:start |keep )?announcing {_HOUR}|announce {_HOUR}"
                 rf"|tell me the time (?:every|each|on the) hour|{_CHIME} on|turn on {_CHIME}|turn {_CHIME} on")
_OFF = re.compile(rf"(?:stop|quit) (?:announcing {_HOUR}|telling me the time (?:every|each|on the) hour)"
                  rf"|{_CHIME} off|turn off {_CHIME}|turn {_CHIME} off")
_STATUS = re.compile(rf"are you (?:still )?announcing {_HOUR}|is {_CHIME} on")


def _plain(text: str) -> str:
    t = " ".join(re.sub(r"[^\w\s]", " ", text.lower().replace("'", "")).split())
    return _TRAILING.sub("", _LEADING.sub("", t))


def hourly_command(text: str) -> str | None:
    """"on", "off" or "status", or None if `text` isn't an hourly-time command.

    A whole short command only: "don't announce the hour" or "announce the meeting" go on to Claude.
    """
    t = _plain(text)
    if _OFF.fullmatch(t):
        return "off"
    if _STATUS.fullmatch(t):
        return "status"
    if _ON.fullmatch(t):
        return "on"
    return None


def hour_line(now: datetime) -> str:
    """What ARVEX says at the full hour of `now`."""
    if now.hour == 0:
        return "It's midnight."
    if now.hour == 12:
        return "It's noon."
    return f"It's {_HOURS[now.hour % 12]} o'clock, sir."
