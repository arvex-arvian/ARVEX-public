"""The PC skill's steps, delays, spoken lines and the phrases it listens for (#70, split out in #1748)."""

from __future__ import annotations

import re
from typing import Literal

STEP = 10  # points for "up" and "down" when no step is given
POWER_DELAY = 3.0  # seconds between the spoken reply and the PC going off; a cancel can stop it
CANT = "I can't do that on this machine."
NO_SPEAKER = "I can't find a speaker."
NO_BRIGHTNESS = "This screen won't let me change its brightness."
NEED_PC_WORD = "Say 'computer' or 'PC' if you mean the machine."
_PC_WORD = re.compile(r"\b(?:computer|pc|laptop)\b", re.I)
_CANCEL = re.compile(r"(?:(?:arvex|please|no|wait|hold on)[\s,.!]*)*(?:cancel(?: that| it)?|stop(?: that| it)?|"
                     r"never ?mind|don'?t|abort)[\s.!]*", re.I)

MediaKey = Literal["play_pause", "next", "previous"]
