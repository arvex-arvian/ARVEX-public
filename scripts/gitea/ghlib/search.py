"""Search qualifiers: what `--search` text means for issue and PR lists."""

from __future__ import annotations

import shlex
from dataclasses import dataclass, field
from datetime import datetime

from .base import GhError
from .helpers import compare, parse_when, split_range

# ---------------------------------------------------------------- search qualifiers


@dataclass
class Search:
    words: list[str] = field(default_factory=list)
    title_only: bool = False
    dates: list[tuple[str, str, datetime]] = field(default_factory=list)  # (field, op, when)
    labels: list[str] = field(default_factory=list)
    state: str = ""

    def since(self) -> datetime | None:
        """A lower bound on updated_at that every match has (a closed or merged item was updated then too)."""
        lows = [w for _, op, w in self.dates if op in (">=", ">")]
        return min(lows) if lows else None

    def matches(self, item: dict) -> bool:
        for name, op, when in self.dates:
            if not compare(op, parse_when(item.get(f"{name}_at") or ""), when):
                return False
        names = {lb.get("name") for lb in item.get("labels") or []}
        if any(lb not in names for lb in self.labels):
            return False
        text = (item.get("title") or "") + ("" if self.title_only else "\n" + (item.get("body") or ""))
        return all(w.lower() in text.lower() for w in self.words)


def parse_search(text: str | None) -> Search:
    s = Search()
    try:
        tokens = shlex.split(text or "")
    except ValueError:
        tokens = (text or "").split()
    for tok in tokens:
        key, _, value = tok.partition(":")
        if value and key in ("created", "updated", "closed", "merged"):
            op, when = split_range(value)
            if when is None:
                raise GhError(f"could not read the date in {tok!r}")
            s.dates.append((key, op, when))
        elif tok == "in:title":
            s.title_only = True
        elif tok in ("in:body", "in:comments"):
            continue
        elif value and key == "label":
            s.labels.append(value)
        elif value and key in ("is", "state") and value in ("open", "closed", "merged"):
            s.state = value
        elif value and key in ("is", "sort", "type", "repo"):
            continue
        else:
            s.words.append(tok)
    return s
