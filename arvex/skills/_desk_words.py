"""What a spoken desk command asks for (#1664). Pure functions, no I/O: `match()` runs these on every utterance.

A phrase moves the desk only when it says "desk" and exactly one clear action, in a short sentence that isn't a
question or a negation and has only desk words in it ("find me a standing desk" is for Claude). "Desk" with no
action or two of them is "unclear", so ARVEX asks instead of guessing. A stop always wins over a movement.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from ..commands import is_stop_command
from . import strip_fillers

Button = Literal["up", "down", "m1", "m2", "m3", "m4", "stop"]

NUDGE_MS = 1000  # one "desk up" or "desk down"
MAX_NUDGE_MS = 2000  # the most one up or down may ask for
MAX_MS = 8000  # the most any press may ask for; the firmware has the same cap
MAX_WORDS = 6  # longer sentences are for Claude

_QUESTION = {"what", "whats", "how", "hows", "why", "should", "when", "where", "which", "who", "is", "are", "does",
             "do", "did", "was", "were", "if"}
_NOT = {"don", "dont", "not", "never", "no", "doesn", "doesnt", "didn", "didnt", "won", "wont", "cant", "cannot",
        "shouldn", "t"}  # "don't" is "don t" once the punctuation is gone
_STOPS = {"stop", "halt"}
_GLUE = {"desk", "to", "go", "move", "put", "set", "now", "height", "position", "mode", "can", "could",
         "you"}  # the only other words a command may have: "can you raise the desk", "desk to standing height"
_ACTIONS: dict[str, Button] = {
    "up": "up", "raise": "up", "higher": "up",
    "down": "down", "lower": "down",
    "standing": "m4", "stand": "m4",
    "sitting": "m1", "sit": "m1",
}
_PAIRS = {"stand up": "standing", "sit down": "sitting"}  # one action, not "stand" plus "up"
_PRESET_WORDS = ("preset", "memory", "position")  # "memory" and "position" only with a number: "standing position"
_NUMBERS = {"1": 1, "one": 1, "2": 2, "two": 2, "3": 3, "three": 3, "4": 4, "four": 4}
_SPOKEN = {"up": "Desk up.", "down": "Desk down.", "m1": "Sitting.", "m4": "Standing.", "stop": "Stopped."}


@dataclass(frozen=True)
class DeskAction:
    button: Button
    ms: int | None  # NUDGE_MS for up and down; None for a preset (sent as two PRESET_MS taps) or stop
    spoken: str  # what ARVEX says once the bridge took it


def capped_ms(button: str, ms: int | None) -> int | None:
    """`ms` cut to what one press may ask for: up and down to MAX_NUDGE_MS, anything to MAX_MS, never below 0."""
    if ms is None:
        return None
    return max(0, min(ms, MAX_NUDGE_MS if button in ("up", "down") else MAX_MS))


def _words(text: str) -> list[str]:
    t = strip_fillers(text, ("the", "my", "a"))
    for pair, one in _PAIRS.items():
        t = f" {t} ".replace(f" {pair} ", f" {one} ").strip()
    return t.split()


def _action(button: Button) -> DeskAction:
    ms = NUDGE_MS if button in ("up", "down") else None
    return DeskAction(button, capped_ms(button, ms), _SPOKEN.get(button) or f"Preset {button[1]}.")


def desk_command(text: str) -> DeskAction | Literal["unclear"] | None:
    """The desk action `text` asks for, "unclear" for "desk" without one clear action, or None (not for the desk)."""
    words = _words(text)
    if "desk" not in words or len(words) > MAX_WORDS or (_QUESTION | _NOT).intersection(words):
        return None  # "don't lower the desk" never moves it
    if _STOPS.intersection(words):
        return _action("stop")  # a stop always wins: "stop the desk going down" never asks which way
    found: set[Button] = set()
    unclear = False
    i = 0
    while i < len(words):
        word, after = words[i], words[i + 1] if i + 1 < len(words) else None
        if word == "preset" or (word in _PRESET_WORDS and after in _NUMBERS):
            if after in _NUMBERS:
                found.add(f"m{_NUMBERS[after]}")  # type: ignore[arg-type]
            else:
                unclear = True  # "desk preset" or "desk preset nine": never a guess
            i += 2
            continue
        if word in _ACTIONS:
            found.add(_ACTIONS[word])
        elif word not in _GLUE:
            return None  # "find me a standing desk", "clean my desk": not a desk command, so for Claude
        i += 1
    return _action(found.pop()) if len(found) == 1 and not unclear else "unclear"


def desk_stop_words(text: str) -> Literal["desk", "plain"] | None:
    """"desk" for a stop that names the desk ("desk stop", "stop the desk going down"), "plain" for a bare stop
    ("stop", "halt", "stop it"), which stops the desk only just after a desk command; None for anything else."""
    words = _words(text)
    if ("desk" in words and _STOPS.intersection(words) and len(words) <= MAX_WORDS
            and not _QUESTION.intersection(words)):
        return "desk"  # stopping is the safe way to be wrong, so any short stop that names the desk counts
    if words == ["halt"] or is_stop_command(" ".join(words)):
        return "plain"
    return None
