"""The niche scan's files (#975): finding the saved scans, writing one, and reading the newest one out.

Moved out of `niche.py` (#1735); `from arvex.autopilot.niche import latest_line` still works.
"""

from __future__ import annotations

import os
import tempfile
from datetime import date, timedelta
from pathlib import Path

from ..text import clean_for_speech
from .niche_check import _day, clean
from .niche_types import (
    _FILE,
    _TOP,
    _WORDS,
    MAX_NAME,
    PLATFORMS,
    SAID_NONE,
    SAID_UNREADABLE,
    SPOKEN_WORDS,
    Decision,
    Niche,
)


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _scans(folder: Path) -> list[tuple[date, Path]]:
    """The scan files in the folder, oldest first. Other files are left alone."""
    found = []
    try:
        entries = list(folder.iterdir())
    except OSError:
        return []
    for path in entries:
        m = _FILE.match(path.name)
        if m is None or not path.is_file():
            continue
        try:
            found.append((date.fromisoformat(m.group(1)), path))
        except ValueError:
            continue
    return sorted(found)


def _label(platform: str, d: Decision) -> str:
    line = f"- **{platform.capitalize()}: {_WORDS[d.action]}**"
    if d.target:
        line += f' {"gig" if platform == "fiverr" else "product"} "{d.target}"'
    return line + (f". {d.note}" if d.note else ".")


def render(niches: list[Niche], decisions: dict[str, Decision], today: date) -> str:
    top = niches[0]
    rows = []
    for i, n in enumerate(niches, 1):
        links = ", ".join(f"[{title}]({url})" for title, url in n.evidence) or "none found"
        rows.append(f"| {i} | {n.name} | {links} | {n.fit or 'n/a'} | {n.score} |")
    lines = [
        f"Top niche: {top.name} (score {top.score}/10).",
        "",
        f"# Niche scan, {today.day} {today.strftime('%b %Y')} (ARVEX autopilot, issue #975)",
        "",
        "| # | Niche | Evidence | Fit for Dilshan | Score /10 |",
        "|---|---|---|---|---|",
        *rows,
        "",
        "## Decisions",
        "",
        "Suggestions only: nothing was changed, published or sent.",
        "",
        *(_label(p, decisions[p]) for p in PLATFORMS),
        "",
    ]
    return "\n".join(lines)


def write_atomic(path: Path, text: str) -> None:
    """A temp file in the same folder, then `os.replace`: a half-written scan is never left behind."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".niche-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def latest_line(folder: Path, today: date) -> str:
    """What "what did the niche scan find?" says: only the fixed first line of the newest scan, at most 30 words.
    Blocking: call it through `asyncio.to_thread`."""
    scans = _scans(folder)
    if not scans:
        return SAID_NONE
    day, path = scans[-1]
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            first = f.readline(400).strip()
    except OSError:
        return SAID_UNREADABLE
    m = _TOP.match(first)
    if m is None:
        return SAID_UNREADABLE
    name = clean_for_speech(clean(m.group(1), MAX_NAME))
    when = "today" if day == today else "yesterday" if day == today - timedelta(days=1) else f"on {_day(day)}"
    said = f"The top niche {when} is {name}, scored {min(int(m.group(2)), 10)} out of 10."
    words = said.split()
    return said if len(words) <= SPOKEN_WORDS else " ".join(words[:SPOKEN_WORDS]).rstrip(",.") + "."
