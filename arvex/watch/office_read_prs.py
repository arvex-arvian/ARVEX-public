"""The PR parsers: merged times, the tickets a merged PR names, and the open PRs (#1634)."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from .office_checks import MergedFacts, PrFacts
from .office_read_base import APPROVED_LABEL, _dicts, _number, _time

BODY_CHARS = 20_000  # a PR body is only searched this far for "Closes #N"
_TITLE_REF = re.compile(r"#(\d{1,6})\b")
_PART_OF = re.compile(r"\bpart\s+of\s+#\d{1,6}\b", re.IGNORECASE)  # a slice of a ticket doesn't finish it
_CLOSES_REF = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\b:?\s+#(\d{1,6})\b", re.IGNORECASE)


def parse_merged(answer: Any) -> tuple[datetime, ...] | None:
    prs = _dicts(answer)
    if prs is None:
        return None
    return tuple(t for p in prs if (t := _time(p.get("merged_at"))) is not None)


def linked_tickets(pr: dict) -> frozenset[int]:
    """The ticket numbers a PR names: #N in its title (but not "part of #N"), or Closes/Fixes/Resolves #N in its
    body. Only the numbers are kept."""
    title, body = pr.get("title"), pr.get("body")
    found = set(_TITLE_REF.findall(_PART_OF.sub("", title))) if isinstance(title, str) else set()
    if isinstance(body, str):
        found |= set(_CLOSES_REF.findall(body[:BODY_CHARS]))
    own = pr.get("number")
    return frozenset(n for n in map(int, found) if n > 0 and n != own)


def parse_merged_links(answer: Any) -> tuple[MergedFacts, ...] | None:
    prs = _dicts(answer)
    if prs is None:
        return None
    return tuple(MergedFacts(t, linked_tickets(p)) for p in prs if (t := _time(p.get("merged_at"))) is not None)


def parse_open(answer: Any) -> tuple[PrFacts, ...] | None:
    prs = _dicts(answer)
    if prs is None:
        return None
    out: list[PrFacts] = []
    for p in prs:
        if not _number(p.get("number")):
            continue
        labels = {lab.get("name") for lab in p.get("labels") or [] if isinstance(lab, dict)}
        mergeable = p.get("mergeable")
        out.append(PrFacts(p["number"], APPROVED_LABEL in labels,
                           mergeable if isinstance(mergeable, bool) else None, _time(p.get("updated_at"))))
    return tuple(out)
