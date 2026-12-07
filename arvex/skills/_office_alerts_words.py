"""How office alerts read their voice commands, and what they answer (moved out of `office_alerts.py`, #1751)."""

from __future__ import annotations

import re

_MAX_WORDS = 10

_ON = re.compile(r"turn on (?:the )?office alerts|turn (?:the )?office alerts (?:back )?on|switch on office alerts"
                 r"|start (?:the )?office alerts|office alerts on")
_URGENT = re.compile(r"(?:only|just) urgent office alerts|office alerts (?:only urgent|urgent only)"
                     r"|urgent office alerts only")
_OFF = re.compile(r"stop (?:the )?office alerts|turn off (?:the )?office alerts|turn (?:the )?office alerts off"
                  r"|no more office alerts|mute (?:the )?office alerts|office alerts off")
_STATUS = re.compile(r"are (?:the )?office alerts on|are office alerts turned on")

_REPLIES = {
    "all": "Office alerts on. I'll tell you if the office gets stuck.",
    "urgent": "Understood. Only if the office stops or a runner goes offline.",
    "off": "Office alerts off.",
}
_ALREADY = {
    "all": "Office alerts are already on.",
    "urgent": "Already on, urgent only.",
    "off": "Office alerts are already off.",
}
_STATUS_REPLIES = {
    "all": "Office alerts are on, for everything.",
    "urgent": "Office alerts are on, urgent only.",
    "off": "Office alerts are off.",
}
