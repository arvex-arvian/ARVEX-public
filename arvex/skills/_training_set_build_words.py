"""The words of "build your training set" (#37): what it hears and what it says.

`parse()` does no I/O, so it is safe in `match()`. The skill itself is `training_set_build.py`. Spoken lines give
counts only: never chat text, a path, a file name or why a chat was left out.
"""

from __future__ import annotations

import re

from . import strip_fillers

_BUILD = re.compile(r"(?:build|rebuild|refresh|update) (?:your|the) training (?:set|data)")
_COUNT = re.compile(r"how many chats (?:could|can) you use for training")

SAID_BUILDING = "Building it now."
SAID_LOG_OFF = ("The daily log is off, so I've left the training set as it was. "
                "Say start keeping a daily log if you'd like one.")
SAID_NOTHING = "There's nothing usable in the log yet, so I've left the training set as it was."
SAID_NOTHING_DRY = "I couldn't use any chats yet. Keep the daily log on and I'll keep collecting."
SAID_UNREADABLE = ("I couldn't read the daily log just now, so I've left the training set as it was. "
                   "Try again in a moment.")


def _plain(text: str) -> str:
    return strip_fillers(text.replace("'", "").replace("’", ""))


def parse(text: str) -> str | None:
    """"build", "count" (a dry run), or None."""
    t = _plain(text)
    if _COUNT.fullmatch(t):
        return "count"
    # Only here: stripping "can you" from the count phrase would leave "how many chats use for training".
    if _BUILD.fullmatch(strip_fillers(t, ("can you", "could you", "now"))):
        return "build"
    return None


def _chats(n: int) -> str:
    return f"{n} chat{'' if n == 1 else 's'}"


def built_line(kept: int, left_out: int) -> str:
    if left_out == 0:
        return f"Done. I kept {_chats(kept)} and left none out."
    return f"Done. I kept {_chats(kept)} and left out {left_out}."


def dry_line(kept: int, left_out: int) -> str:
    leave = "would leave none out" if left_out == 0 else f"would leave out {left_out}"
    return f"I could use {_chats(kept)} and {leave}. I haven't changed anything."
