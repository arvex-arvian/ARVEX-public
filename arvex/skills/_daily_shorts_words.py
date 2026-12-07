"""The daily Shorts skill's phrases and said lines (#1850), kept apart from its logic."""

from __future__ import annotations

import re

from ..youtube.channels import CHANNELS
from . import strip_fillers

_EXTRA = ("can you", "could you", "will you", "for me", "now")
_NAME = r"([a-z]+)"
_ON = re.compile(r"(?:make |do |turn on |start )?(?:two|2) (?:youtube )?shorts (?:a|per|each|every) day (?:for|on) "
                 + _NAME + r"|(?:turn on|switch on|start) (?:the )?daily shorts (?:for|on) " + _NAME
                 + r"|daily shorts (?:for|on) " + _NAME)
_OFF = re.compile(r"(?:stop|turn off|switch off|pause|cancel|end) (?:the )?daily shorts"
                  r"|(?:turn|switch) (?:the )?daily shorts off|(?:the )?daily shorts off")
_STATUS = re.compile(r"how (?:are|is) (?:the )?daily shorts (?:going|doing)"
                     r"|(?:the )?daily shorts status|are (?:the )?daily shorts on")

KNOWN = " and ".join([", ".join(c.name for c in CHANNELS[:-1]), CHANNELS[-1].name])
SAID_ON = "Daily Shorts on for {name}: I'll draft 2 a day, and each one waits for your OK."
SAID_SAME = "Daily Shorts are already on for {name}."
SAID_SWITCHED = "Switched daily Shorts from {old} to {new}."
SAID_UNKNOWN = f"I don't run that channel, so nothing changed. I run {KNOWN}."
SAID_OFF = "Daily Shorts are off."
SAID_WAS_OFF = "Daily Shorts were already off."
SAID_DISABLED = "Daily Shorts are switched off in settings. Set ARVEX_DAILY_SHORTS to 1 and restart me first."
SAID_SAVE_FAILED = "I couldn't save that, so nothing changed."
SAID_STATUS = ("Daily Shorts on for {name}: {made} made today, {waiting} waiting for your OK, next posts {a} and {b}, "
               "Melbourne time.")

# The job's result lines
LINE_OFF = "daily Shorts are off"
LINE_SKIPPED = "the Short is skipped today"
LINE_BUSY = "{n} things wait for your OK"
LINE_DONE = "both daily Shorts are made today"
LINE_NO_IDEA = "no new Short idea"
LINE_NO_VOICE = "daily Short script saved; voiceover failed"
LINE_NO_VIDEO = "daily Short script and voiceover saved; video not made"
LINE_MADE = "daily {name} Short {n} of 2 made, waiting for your review"


def heard(text: str) -> tuple[str, str] | None:
    """("on", spoken name), ("off", "") or ("status", ""), or None when it isn't a daily Shorts command."""
    t = strip_fillers(text, _EXTRA)
    if found := _ON.fullmatch(t):
        return ("on", next(g for g in found.groups() if g))
    if _OFF.fullmatch(t):
        return ("off", "")
    if _STATUS.fullmatch(t):
        return ("status", "")
    return None
