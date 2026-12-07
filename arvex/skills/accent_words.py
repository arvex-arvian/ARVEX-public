"""What accent calibration hears and says (#679, #682), and the small helpers its sessions share.

Moved out of `accent.py` (#1752); `from arvex.skills.accent import X` still works for every name here.
"""

from __future__ import annotations

import re
from pathlib import Path

from . import strip_fillers

_ASK = re.compile(r"(?:how well (?:(?:do|can) you )?hear me|accent check results?)")
_LEARN = re.compile(r"(?:learn|calibrate) my accent|help you understand my accent")
_DELETE = re.compile(r"delete my accent recordings")
_EXTRA = ("tell me", "now")
_SKIP = {"skip", "skip it", "skip this", "skip this one", "next", "next one"}
_YES = {"yes", "yes please", "yeah", "go ahead"}

LINES_PER_SESSION = 10
RESULT_SECONDS = 1.2  # how long the result of a line stays on the face
ANSWER_SECONDS = 8.0  # to say yes or no
TITLE = "Learn my accent"
MAX_SPOKEN_WORDS = 5

SAID_INTRO = "Ten short lines. Read each one when it appears. Say skip or stop at any time. Read this one."
SAID_NEXT = "Read this one."
SAID_AGAIN = "I didn't catch that. Have another go."
SAID_NO_LINES = "I haven't got any lines to read."
SAID_SAVED = "Done. I'll spell them right from now on."
SAID_NOT_SAVED = "Right, I won't save them."
SAID_NO_RECORDINGS = "There aren't any accent recordings."
SAID_DELETED = "Deleted."
SAID_KEPT = "Kept them."
SAID_SAVE_FAILED = "I couldn't save your recordings, so I'll stop there."


def _plain(text: str) -> str:
    return strip_fillers(text, _EXTRA)


def _lines_word(n: int) -> str:
    return f"{n} line" if n == 1 else f"{n} lines"


def _spoken_list(words: list[str]) -> str:
    shown = words[:MAX_SPOKEN_WORDS]
    return shown[0] if len(shown) == 1 else ", ".join(shown[:-1]) + " and " + shown[-1]


def _clips(folder: Path) -> list[Path]:
    # save_clip writes {number:02d}.wav, so line 100 and up is "100.wav": match any all-digit name
    return sorted(p for p in folder.glob("*.wav") if p.stem.isdigit())


def _pick(folder: Path, lines: list[str]) -> list[tuple[int, str]]:
    """Ten (number, line) pairs: lines with no clip yet first, then the rest, each in order."""
    numbered = list(enumerate(lines, start=1))
    fresh = [(n, t) for n, t in numbered if not (folder / f"{n:02d}.wav").exists()]
    done = [(n, t) for n, t in numbered if (folder / f"{n:02d}.wav").exists()]
    return (fresh + done)[:LINES_PER_SESSION]
