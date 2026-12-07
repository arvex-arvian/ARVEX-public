"""The character channel's saved state, the batch result and the text helpers (split out of
`character_channel.py`, #1746)."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path

from ..youtube import character as ch
from ._character_channel_text import _FILLER, DONE_ALL, DONE_ALREADY, DONE_NO_POSES, DONE_TIME, DONE_UNREACHABLE

log = logging.getLogger(f"{__package__}.character_channel")  # the same logger as before the split


@dataclass
class ChannelState:
    """`state.json`: the voice, the counter and how many of this batch week's videos are made."""

    voice: str
    counter_start: int  # the profile's when `next` was set; editing the profile resets the counter
    next: int  # the counter on the next video
    week: str = ""  # the batch week: the date of its Saturday slot
    made: int = 0


@dataclass
class BatchResult:
    wanted: int
    made: int = 0
    skipped: int = 0  # failed the script rules twice
    failed: int = 0  # the voice, the cards or the edit failed
    no_poses: bool = False
    unreachable: bool = False
    out_of_time: bool = False
    stopped: bool = False  # the channel was turned off part way
    already: bool = False  # the week was made in full and nobody asked for a fresh batch

    def line(self, name: str) -> str:
        """The routine's result line (said in the note after a run by hand)."""
        if self.already:
            return DONE_ALREADY.format(name=name)
        if self.unreachable and not self.made:
            return DONE_UNREACHABLE.format(name=name)
        if self.no_poses and not self.made:
            return DONE_NO_POSES.format(name=name)
        if self.out_of_time:
            return DONE_TIME.format(name=name, made=self.made, n=self.wanted)
        if self.made == self.wanted:
            return DONE_ALL.format(name=name, n=self.made)
        parts = [f"{name}'s videos, {self.made} of {self.wanted} made."]
        if self.skipped:
            parts.append(f"{self.skipped} didn't pass the script check.")
        if self.failed:
            parts.append(f"{self.failed} couldn't be voiced or edited.")
        if self.no_poses:
            parts.append("Poses not found for the rest.")
        if self.unreachable:
            parts.append("I couldn't reach my writing service for the rest.")
        if self.stopped:
            parts.append("The channel was turned off.")
        return " ".join(parts)


def _plain(text: str, name: str) -> str:
    """Lowercase words with the filler gone and every way of naming the character as "byte"."""
    t = text.lower().replace("'", "").replace("’", "")
    t = " ".join(_FILLER.sub(" ", re.sub(r"[^\w\s]", " ", t)).split())
    names = {"characters", "character", "bytes", "byte", "bites", "bite", "owls", "owl", name.lower(),
             name.lower() + "s"}  # "bite": how speech-to-text may hear "Byte"
    pattern = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    return re.sub(rf"\b(?:the )?(?:{pattern})\b", "byte", t)


def _and(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def load_state(path: Path, profile: ch.Profile) -> ChannelState:
    """The saved state, or a fresh one. A broken file is logged and starts fresh; a voice that isn't in the
    profile is the profile's default; a changed `counter_start` in the profile resets the counter."""
    fresh = ChannelState(profile.voice, profile.counter_start, profile.counter_start)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        state = ChannelState(**raw)
        if not (isinstance(state.voice, str) and isinstance(state.week, str)
                and all(isinstance(v, int) and not isinstance(v, bool)
                        for v in (state.counter_start, state.next, state.made))):
            raise TypeError("bad field")
    except FileNotFoundError:
        return fresh
    except (OSError, ValueError, TypeError) as exc:
        log.warning("The character channel's state could not be read (%s); starting fresh.", type(exc).__name__)
        return fresh
    if profile.voice_named(state.voice) is None:
        state.voice = profile.voice
    if state.counter_start != profile.counter_start:
        state.counter_start = state.next = profile.counter_start
    return state
