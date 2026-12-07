"""What the YouTube Short visuals skill hears and says (#844): its commands and the spoken report.

Moved out of `youtube_visuals.py` (#1752); `from arvex.skills.youtube_visuals import X` still works for every name here.
"""

from __future__ import annotations

import re

from ..youtube.visuals import Report, say_numbers

_FILLER = re.compile(r"\b(?:hey|arvex|arvix|arvis|please|can you|could you|will you|would you|now)\b")
_WORDS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen twenty".split())}
_NUM = r"(\d{1,2}|" + "|".join(w for w in _WORDS if w != "zero") + ")"
_MAKE = re.compile(r"make (?:the |my )?visuals(?: for (?:this|the|my) (?:short|youtube short))?")
_USE = re.compile(rf"use (?:the )?(screen|face|title card|title|stock) for line {_NUM}")
_ASK = re.compile(rf"what(?: is|s| s) on line {_NUM}")
_RECORD = re.compile(rf"record line {_NUM}")
_STOP = re.compile(r"stop recording")
_EDIT = re.compile(r"(?:put (?:the |my |this )?short together|edit (?:the |my |this )?short|"
                   r"make (?:the |my )?(?:short|youtube short) video|make the video for (?:this|the|my) short)")
_KIND = {"title card": "title"}


def _plain(text: str) -> str:
    t = re.sub(r"[^\w\s]", " ", text.lower())
    return " ".join(_FILLER.sub(" ", t).split())


def _number(word: str) -> int:
    return int(word) if word.isdigit() else _WORDS[word]


def spoken_report(report: Report) -> str:
    """One short sentence (after any note such as the missing stock key)."""
    if report.stopped:
        return report.stopped
    if report.total == 0:
        return "I can't find a script with any lines."
    parts = [f"Made {len(report.made)} of {report.total} clips."]
    if report.needs_screen:
        verb = "needs" if len(report.needs_screen) == 1 else "need"
        parts.append(f"{say_numbers(report.needs_screen)} {verb} the screen: say 'record line "
                     f"{report.needs_screen[0]}' when it's ready.")
    if report.failed:
        parts.append(f"{say_numbers(report.failed)} didn't work.")
    return " ".join([*report.notes, *parts])
