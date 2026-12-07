"""The short report's repeat lines (#2374): an issue that came back, and why its guard missed it.

Every issue Dilshan raises gets an incident file the same day (docs/office-runbook.d/100-adding-an-incident.md) with
**Root cause**, **Guard** and **Repeat of**. A repeat names the earlier incident's number in **Repeat of** and says
why that one's guard missed it in **Guard missed**. This reads the incident files dated on a day the window touches
(from the file name, `NNN-YYYY-MM-DD-slug.md`) and gives one line per repeat:
`Repeat of incident 140: guard <earlier incident's Guard> missed: <reason>` ("incident", not "#", so it doesn't read
as a Gitea ticket; `10` and `010` are the same incident). Only the number, a guard name (a path is cut to its file
name) and the reason, cut to REASON_WORDS words of plain ASCII, go out.
"""
from __future__ import annotations

import datetime as dt
import pathlib
import re

NAME = re.compile(r"(\d{1,4})-(\d{4}-\d{2}-\d{2})-[\w.-]+\.md")
REPEAT = re.compile(r"^\s*-?\s*\*\*Repeat of\*\*\s*:?\s*(?:#|incident\s+)?(\d{1,4})\b", re.I | re.M)
GUARD = re.compile(r"^\s*-?\s*\*\*Guard\*\*\s*:?\s*(.+)$", re.I | re.M)
MISSED = re.compile(r"^\s*-?\s*\*\*Guard missed\*\*\s*:?\s*(.+)$", re.I | re.M)
REASON_WORDS = 12
GUARD_WORDS = 6


def _plain(text: str, most: int) -> str:
    """ASCII words only, no markdown, at most `most` words; a path keeps only its file name."""
    text = re.sub(r"[^\s`*]*[/\\]([^\s`*/\\]+)", r"\1", text)
    text = text.encode("ascii", "ignore").decode().replace("`", "").replace("*", "")
    return " ".join(text.split()[:most]).rstrip(".,;:")


def _field(pattern: re.Pattern, text: str) -> str | None:
    m = pattern.search(text)
    return m.group(1) if m else None


def _guard_of(files: list[pathlib.Path], number: int) -> str:
    """The **Guard** of incident `number` (its file name starts with it, zero-padded or not), or "unnamed"."""
    for path in files:
        m = NAME.fullmatch(path.name)
        if not m or int(m.group(1)) != number:
            continue
        try:
            guard = _field(GUARD, path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            continue
        if guard and (name := _plain(guard, GUARD_WORDS)):
            return name
    return "unnamed"


def repeats(folder: pathlib.Path, first: dt.date, last: dt.date) -> list[str] | None:
    """One line per repeat incident dated first..last, oldest first. None when the folder can't be read."""
    try:
        files = sorted(folder.iterdir())
    except OSError:
        return None
    out = []
    for path in files:
        m = NAME.fullmatch(path.name)
        try:
            if not m or not first <= dt.date.fromisoformat(m.group(2)) <= last:
                continue
            text = path.read_text(encoding="utf-8")
        except (ValueError, OSError):
            continue
        earlier = _field(REPEAT, text)
        if earlier is None:
            continue
        reason = _plain(_field(MISSED, text) or "", REASON_WORDS) or "not written"
        out.append(f"Repeat of incident {int(earlier):03d}: guard {_guard_of(files, int(earlier))} missed: {reason}.")
    return out
