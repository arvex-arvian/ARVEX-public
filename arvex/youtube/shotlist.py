"""Read a Short's shot list from its `script.md`: one shot per line, with an optional hint.

    1. screen: the dashboard
    stock: city at night
    title: Three tips
    face: Hello, I'm ARVEX
    A line with no hint becomes a title card.

Blank lines and `#` headings are skipped. Line numbers count shots, from 1. A hint that isn't known is
reported on the shot (`error`), never guessed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

KINDS = ("screen", "face", "title", "stock")
MAX_SHOTS = 20
MAX_TEXT = 300
_MARKER = re.compile(r"^(?:\d{1,3}[.)]|[-*])\s+")
_HINT = re.compile(r"^([A-Za-z]+):\s*(.*)$")


@dataclass(frozen=True)
class Shot:
    n: int
    text: str
    kind: str | None  # one of KINDS, or None when the hint is unknown
    query: str = ""  # the search words for stock
    error: str = ""  # spoken-friendly reason when kind is None


def parse(text: str) -> list[Shot]:
    shots: list[Shot] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        line = _MARKER.sub("", line, count=1)
        if not line:
            continue
        if len(shots) >= MAX_SHOTS:
            break
        n = len(shots) + 1
        found = _HINT.match(line)
        if found is None:
            shots.append(Shot(n, line[:MAX_TEXT], "title"))
            continue
        hint, rest = found.group(1).lower(), found.group(2).strip()[:MAX_TEXT]
        if hint not in KINDS:
            shots.append(Shot(n, line[:MAX_TEXT], None, error=f"line {n} has an unknown hint, {hint}"))
        elif hint == "stock":
            shots.append(Shot(n, rest, "stock", query=rest))
        else:
            shots.append(Shot(n, rest, hint))
    return shots
