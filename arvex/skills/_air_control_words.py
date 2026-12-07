"""What Air Control (#1209) hears and says. The lines follow docs/owner-rules.md as written. Part of air_control.py."""

from __future__ import annotations

import re

from . import strip_fillers

ANNOUNCE = "Sir, I need to control the mouse for air control, please stay away for about 5 seconds."
HAND_BACK = "OK sir, continue."
CAMERA_OFF = "The camera is off. Say 'turn the camera on' first, then turn air control on."
SETUP = "Air control needs a one-time setup, see the docs."
SETUP_LINES = {
    "deps": SETUP,
    "model": SETUP,
    "camera": "I couldn't open the camera for air control. Another app may be using it.",
    "desktop": "Air control only works on the Windows PC.",
}
DISABLED = "Air control is turned off in my settings."
ALREADY_ON = "Air control is already on."
PAUSED = "Air control paused. Say resume air control to carry on."
RESUMED = "Air control back on."
WHEN_OFF = {"off": "Air control is already off.", "pause": "Air control is off.",
            "resume": "Air control is off. Say turn air control on."}
STATUS = {"off": "No, air control is off.", "paused": "Yes, air control is paused."}
STATUS_ON = "Yes, air control is on."

_EXTRA = ("can you", "could you", "will you", "would you", "for me", "now")
_AIR = r"(?:the )?air control"
_PATTERNS = (
    ("on", re.compile(rf"(?:(?:turn|switch) {_AIR} on|(?:start|enable) {_AIR}|{_AIR} on)")),
    ("off", re.compile(rf"(?:(?:turn|switch) {_AIR} off|(?:stop|disable|end|quit|exit) {_AIR}|{_AIR} off)")),
    ("pause", re.compile(rf"pause {_AIR}")),
    ("resume", re.compile(rf"(?:resume|continue|unpause) {_AIR}")),
    ("ask", re.compile(rf"is {_AIR} (?:on|off|running|paused|active)")),
)


def match_air(text: str) -> str | None:
    """"on", "off", "pause", "resume" or "ask" for a short whole command, else None."""
    t = strip_fillers(text, _EXTRA)
    return next((request for request, pattern in _PATTERNS if pattern.fullmatch(t)), None)


def status_line(mode: str) -> str:
    """The answer to "is air control on?" for the worker's mode ("off" when there is no worker)."""
    return STATUS.get(mode, STATUS_ON)
