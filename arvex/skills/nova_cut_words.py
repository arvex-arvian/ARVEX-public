"""What the Sunday Short cut skill hears and says (#1115): its commands, spoken lines and limits.

Moved out of `nova_cut.py` (#1752); `from arvex.skills.nova_cut import X` still works for every name here.
"""

from __future__ import annotations

import re

from ..youtube.cut import APPROVED, MAKING, NO_LONG, NOT_CUT, PICKED, READY, UPLOADED_STATE
from . import strip_fillers

PUSH_BUDGET = "shorts"
PUSH_TIMEOUT = 30.0
MAX_TOKENS = 1500
SAID_ON_IT = "On it, sir. I'll tell you when the Short is ready."
SAID_BUSY = "I'm already cutting one, sir."
SAID_NO_LONG = "There's no long Nova video this week, sir."
SAID_ALREADY = "This week's Nova video already has its Short, sir. Say review the Short."
SAID_READY = "The Short is cut from the Nova video, sir. Pick A, B or C, then review it."
SAID_FILE = "I couldn't read or save a file for the Short, sir."
SAID_SWITCHED_OFF = "Done, sir. No Sunday Short until you turn it on."
SAID_SWITCHED_ON = "Done, sir. A Short is cut from the Nova video every Sunday at 9."
SAID_ALREADY_OFF = "The Sunday Short is already off, sir."
SAID_ALREADY_ON = "The Sunday Short is already on, sir."
SAID_SAVE_FAILED = "I couldn't save that, sir. The Sunday Short stays {state}."
STATE_LINES = {
    NO_LONG: "There's no long Nova video this week, sir.",
    NOT_CUT: "Not yet, sir. Say cut a Short from this week's Nova video.",
    MAKING: "The cut didn't finish, sir. Say cut a Short from this week's Nova video to try again.",
    READY: "Yes, sir. It's ready to look at. Pick A, B or C.",
    PICKED: "Yes, sir. You've picked an option. Say review the Short to approve it.",
    APPROVED: "It's approved and waiting to upload, sir.",
    UPLOADED_STATE: "It's already uploaded, sir.",
}
OFF_NOTE = " The Sunday Short is switched off."
_EXTRA = ("can you", "could you", "will you", "would you", "now", "for me")
_CUT = re.compile(r"(?:cut|make) (?:me )?an? (?:youtube )?shorts? from (?:this week(?: s|s)?|the|this|my) "
                  r"(?:nova )?(?:long )?(?:nova )?video")
_OFF = re.compile(r"turn (?:the |that )?sunday shorts? off|turn off (?:the )?sunday shorts?")
_ON = re.compile(r"turn (?:the |that )?sunday shorts? on|turn on (?:the )?sunday shorts?")
_READY = re.compile(r"is (?:the )?sunday shorts? ready")


def _plain(text: str) -> str:
    return strip_fillers(text, _EXTRA)
