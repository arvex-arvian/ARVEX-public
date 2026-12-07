"""What away mode says, and how it reads its voice commands (moved out of `away_mode.py`, #1751)."""

from __future__ import annotations

import re

from . import strip_fillers

MAX_WORDS = 8

SAID_ON = "Away mode on. The PC won't sleep while it's plugged in."
SAID_ALREADY_ON = "Away mode is already on."
SAID_OFF = "Welcome back. Sleep settings restored."
SAID_ALREADY_OFF = "Away mode is already off."
SAID_STATUS_OFF = "Away mode is off."
SAID_STATUS_ON = "Away mode is on, since {day}."
SAID_FAILED = "I couldn't change the sleep settings, so nothing changed."
SAID_RESTORE_FAILED = "I couldn't put the sleep settings back. Say it again, or set them in Settings, Power."
SAID_BROKEN = "I can't read the saved sleep settings. Set them in Settings, Power."
SAID_NOT_WINDOWS = "Away mode only works on Windows."

_ON = re.compile(r"(?:im|i am) going (?:away|on a trip|on holiday|travelling|traveling)"
                 r"|keep (?:the|my) (?:pc|computer|laptop) awake|turn on away mode|turn away mode on|away mode on")
_OFF = re.compile(r"(?:im|i am) (?:back home|home)|let (?:the|my) (?:pc|computer|laptop) sleep(?: again)?"
                  r"|turn off away mode|turn away mode off|away mode off")
_STATUS = re.compile(r"is away mode on|is (?:the|my) (?:pc|computer|laptop) staying awake|are you in away mode")


def away_command(text: str) -> str | None:
    """"on", "off" or "status" for a whole short sentence, else None."""
    t = strip_fillers(text.replace("'", "").replace("’", ""))
    if not t or len(t.split()) > MAX_WORDS:
        return None
    if _STATUS.fullmatch(t):
        return "status"
    if _ON.fullmatch(t):
        return "on"
    if _OFF.fullmatch(t):
        return "off"
    return None
