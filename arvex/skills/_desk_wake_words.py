"""The phrases of the desk-on-wake switches (#1666): anchored, short, no free text."""

from __future__ import annotations

import re

from ._desk_wake import Which

MAX_WORDS = 10
NUMBERS = {"1": 1, "one": 1, "2": 2, "two": 2, "3": 3, "three": 3, "4": 4, "four": 4}
SUBJECT = r"desk (?:up on (?P<w>wake)|down on (?P<s>sleep))"
ON_FIRST = re.compile(rf"(?:turn|switch) (?P<on>on|off) (?:{SUBJECT}|(?P<it>it))")
ON_LAST = re.compile(rf"(?:turn|switch) (?:{SUBJECT}|(?P<it>it)) (?P<on>on|off)")
PRESET = re.compile(rf"{SUBJECT} preset m? ?(?P<n>[1-4]|one|two|three|four)")
STATUS = re.compile(rf"is {SUBJECT} (?:switched |turned )?on")


def which_of(m: re.Match[str]) -> Which:
    return "wake" if m["w"] else "sleep"
