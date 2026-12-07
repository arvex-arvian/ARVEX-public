""""How fast are you?" (#1962): the median and worst voice start of the last ten spoken turns, then the thinking
time on chat and on tool turns among them.

The days ("how fast are you today?") stay in `reply_speed.py`. This reads the same `Turn timing` lines through
`read_turns`: `voice` (the seconds from the end of the pause to the first word) and, for turns whose line names a
`kind`, the brain time `reply - text`.
"""

from __future__ import annotations

import re
from statistics import median

from .reply_speed_log import Turn

RECENT_TURNS = 10
_WORDS = {1: "turn", 2: "two turns", 3: "three turns", 4: "four turns", 5: "five turns", 6: "six turns",
          7: "seven turns", 8: "eight turns", 9: "nine turns", 10: "ten turns"}
# "how fast are you" with no day, and close wordings; "... today" is the daily report in reply_speed.py.
RECENT_ASK = re.compile(r"how (?:fast|quick) (?:are you|have you been|are your replies|are your answers)"
                        r"(?: (?:lately|recently|now|these days))?|whats your (?:recent )?reply time")


def recent_sentence(turns: list[Turn], count: int = RECENT_TURNS) -> str | None:
    """The answer for the newest `count` turns (oldest first in `turns`), or None when there are none."""
    newest = turns[-count:]
    last = [t.voice for t in newest]
    if not last:
        return None
    if len(last) == 1:
        said = f"On your last turn I started speaking in {last[0]:.1f} seconds."
    else:
        said = (f"Over your last {_WORDS.get(len(last), f'{len(last)} turns')} I started speaking in a median of "
                f"{median(last):.1f} seconds, worst {max(last):.1f}.")
    brain = brain_sentence(newest)
    return said if brain is None else f"{said} {brain}"


def brain_sentence(turns: list[Turn]) -> str | None:
    """Thinking time (reply minus text) on chat and on tool turns, each said only when `turns` has one; None when
    neither has (older lines carry no kind, so they count in the voice start only)."""
    parts = []
    for kind, name in (("chat", "chat turns"), ("tools", "tool turns")):
        brain = [max(t.reply - t.text, 0.0) for t in turns if t.kind == kind and t.reply is not None]
        if brain:
            unit = "" if parts else " seconds"
            parts.append(f"{median(brain):.1f}{unit} on {name}, worst {max(brain):.1f}")
    return f"Thinking took a median of {', and '.join(parts)}." if parts else None
