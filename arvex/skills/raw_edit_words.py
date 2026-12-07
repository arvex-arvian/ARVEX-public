"""What the raw-clips edit skill hears and says (#2083): its command and its spoken lines."""

from __future__ import annotations

import re

from . import strip_fillers

PUSH_TIMEOUT = 30.0
SAID_ON_IT = "On it, sir. I'll tell you when the edit's ready."
SAID_BUSY = "I'm already editing your clips, sir."
SAID_NO_WHISPER = "Whisper isn't loaded, sir, so I can't edit the clips."
SAID_READY = "Your edit is ready on the preview page, sir. It's {seconds} seconds. Nothing goes up without your OK."
SAID_ALREADY = "Those clips are already edited, sir. It's on the preview page."
SAID_RENDER = "I couldn't render the edit, sir."
SAID_FILE = "I couldn't read or save a file for the edit, sir."
SAID_BROKE = "Something went wrong with the edit, sir."
_EXTRA = ("can you", "could you", "will you", "would you", "now", "for me")
# "edit my short" belongs to the Shorts edit step (youtube_visuals_words._EDIT): never matched here.
_EDIT = re.compile(r"edit (?:these|(?:my|the|these) (?:raw )?clips|my (?:raw )?footage)")


def _plain(text: str) -> str:
    return strip_fillers(text, _EXTRA)


def done_line(seconds: float, notes: list[str]) -> str:
    """The "ready" line, after what was skipped (clip numbers only, never names or words)."""
    return " ".join([*notes, SAID_READY.format(seconds=round(seconds))])
