"""The brain sources skill's answers to "which brains are on?" and "how much Max plan is left today?" (#963, #47).

Moved out of `brain_sources.py` (#1752); `from arvex.skills.brain_sources import X` still works for every name here.
"""

from __future__ import annotations

from ..sources import SourceSwitches
from ..text import clean_for_speech
from ..usage import FREE, SOURCES
from .brain_sources_words import (
    LF_STATUS_OFF,
    LF_STATUS_ON,
    LF_STATUS_PAUSED,
    NAMES,
    SAID_MAX_OFF,
    SAID_NO_KEY_STATUS,
)
from .pc import say_number


def _has_local(brain) -> bool:
    backup = getattr(brain, "backup", None)
    return backup is not None and backup.kind == "local"


def status_line(sw: SourceSwitches, brain=None) -> str:
    """Which sources are on, then whether local first is on (when the brain is known)."""
    if brain is not None and brain.client is None and _has_local(brain) and sw.is_on(FREE):
        return SAID_NO_KEY_STATUS
    on = [NAMES[s] for s in SOURCES if sw.is_on(s)]
    off = [NAMES[s] for s in SOURCES if not sw.is_on(s)]
    line = "I'm using " + (" and ".join(on) if on else "nothing") + "."
    if off:
        rest = " and ".join(off)
        line += " " + rest[0].upper() + rest[1:] + (" is" if len(off) == 1 else " are") + " off."
    if brain is not None:
        # The same rule as Brain.reply: local first only answers while free models are on.
        if not getattr(brain, "local_first", False):
            line += " " + LF_STATUS_OFF
        else:
            line += " " + (LF_STATUS_ON if sw.is_on(FREE) else LF_STATUS_PAUSED)
    return line


async def left_line(brain) -> str:
    """"Seven work jobs and forty minutes left on the Max plan today." """
    left = await brain.left_today() if brain is not None else None
    if left is None:
        return SAID_MAX_OFF
    jobs, minutes = left
    if jobs == 0 or minutes == 0:
        return "The Max plan's daily cap is used up, so work jobs use the API until tomorrow."
    job_word = "work job" if jobs == 1 else "work jobs"
    minute_word = "minute" if minutes == 1 else "minutes"
    def words(n: int) -> str:
        return say_number(n) if n < 100 else str(n)

    return clean_for_speech(f"{words(jobs).capitalize()} {job_word} and {words(minutes)} {minute_word} "
                            "left on the Max plan today.")
