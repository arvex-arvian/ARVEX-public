"""A long video's errors and its `timeline.json` (#1114): chapter times and step reveals, read and written.

Moved out of `longvoice.py` (#1769), which re-exports every name here so `from arvex.youtube.longvoice import X`
keeps working.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

VERSION = 1


class LongVideoError(Exception):
    """The long video can't go on. The message is plain words that are safe to speak or log (never script text)."""


class LongVideoRejected(LongVideoError):
    """A finished part broke a hard rule (the length, a chapter, the size), so this draft is no good: a rerun must
    start from a fresh script rather than pick the folder up again. `hint` is one plain line for that script's
    prompt (numbers and fixed words only, never script text), or ""."""

    def __init__(self, message: str, hint: str = "") -> None:
        super().__init__(message)
        self.hint = hint


@dataclass(frozen=True)
class ChapterTime:
    n: int
    kind: str
    title: str
    start: float
    end: float
    reveals: tuple[float, ...] = ()

    @property
    def seconds(self) -> float:
        return self.end - self.start


@dataclass(frozen=True)
class Timeline:
    seconds: float
    chapters: tuple[ChapterTime, ...] = field(default_factory=tuple)

    def to_json(self) -> dict:
        return {"version": VERSION, "seconds": round(self.seconds, 3),
                "chapters": [{"n": c.n, "kind": c.kind, "title": c.title, "start": round(c.start, 3),
                              "end": round(c.end, 3), "reveals": [round(r, 3) for r in c.reveals]}
                             for c in self.chapters]}


def read_timeline(path: Path) -> Timeline:
    """The timeline in `path`. ValueError (or OSError) when it isn't a version 1 timeline in the agreed shape."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("version") != VERSION or not isinstance(data.get("chapters"), list):
        raise ValueError("not a timeline.json v1")
    try:
        chapters = tuple(ChapterTime(int(c["n"]), str(c["kind"]), str(c["title"]), float(c["start"]), float(c["end"]),
                                     tuple(float(r) for r in c.get("reveals", ()))) for c in data["chapters"])
        return Timeline(float(data["seconds"]), chapters)
    except (KeyError, TypeError):
        raise ValueError("a chapter without its fields") from None
