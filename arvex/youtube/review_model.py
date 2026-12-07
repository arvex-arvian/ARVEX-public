"""The approve step's names and shapes (#845), moved out of `review.py` (#1766): file names, limits, the folder
lock, `ReviewKind` (a Short or a long video, #1114), `CheckResult`, and reading `script.json`."""

from __future__ import annotations

import json
import logging
import re
import threading
from dataclasses import dataclass
from pathlib import Path

from .plan import ShortFolder

log = logging.getLogger("arvex.youtube.review")  # the same logger name as before the split

REVIEW = "review.json"
VIDEO = "short.mp4"  # made by the edit step (youtube/edit.py)
VOICE = "voice.wav"  # made by the voiceover step (youtube/voiceover.py), together with words.json
CHUNK = 1024 * 1024  # video_hash reads this much at a time
HISTORY = 20  # not_repetitive looks at this many earlier Shorts
SAME_HOOK = 0.6  # word overlap from which two hooks count as the same
OWN_KINDS = ("screen", "face", "title", "stickman", "cut")  # made by ARVEX itself, so no outside licence ("cut": #1115)
_CLIP = re.compile(r"^line-(\d+)-(screen|face|title|stock|stickman|cut)\.mp4$")
LONG_ID = re.compile(r"^\d{4}-\d{2}-\d{2}-[a-z0-9-]+$")  # a long video's folder name (`<date>-<slug>`)
YOUTUBE_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
NO_LINK = "upload the long video first"  # a cut whose long video has no YouTube link yet (#1115)
LONG_CHANGED = "the long video changed since this Short was cut, so cut it again"
LONG_GONE = "the long video's file is missing"
_WORD = re.compile(r"[a-z0-9']+")
LETTERS = ("A", "B", "C")
OPTION_TITLE_MAX = 60  # " #Shorts" still fits YouTube's 100 characters
CHANGES_KEPT = 5
_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def folder_lock(path: Path) -> threading.Lock:
    """One lock per Short folder, for every write of its `script.json` and `review.json` (phone and voice)."""
    key = str(path.resolve())
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, threading.Lock())


@dataclass(frozen=True)
class ReviewKind:
    """What differs between a Short and a long video (#1114): the video file, the files an approval is tied to
    (besides the video's own SHA-256), which owner questions are asked (None: a Short's own rule), and whether
    option A, B or C must be picked."""

    name: str
    video: str
    files: tuple[str, ...]
    owner_ids: tuple[str, ...] | None
    needs_choice: bool


SHORT = ReviewKind("short", VIDEO, ("script.json", "credits.json"), None, True)
LONG_VIDEO = "long.mp4"
LONG = ReviewKind("long", LONG_VIDEO, ("script.json", "captions.srt", "description.txt"),
                  ("tools_tested", "real_value", "synthetic_label", "honest_title_thumbnail"), False)
TOOL_OVERLAP = 0.6  # tool-name overlap from which two long videos count as the same


@dataclass(frozen=True)
class CheckResult:
    item_id: str
    passed: bool | None  # None: waiting for Dilshan
    note: str = ""


def _read_json(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _script(folder: ShortFolder) -> dict:
    data = _read_json(folder.path / "script.json")
    return data if isinstance(data, dict) else {}
