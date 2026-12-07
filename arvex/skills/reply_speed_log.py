"""Reading reply times from logs/arvex.log for the reply speed skill (#788).

Only the `Turn timing (from the end of your pause)` lines are read; see `reply_speed.py` for what each number means.
Moved out of `reply_speed.py` (#1752); `from arvex.skills.reply_speed import X` still works for every name here.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

log = logging.getLogger(__name__)

LOG_BACKUPS = 3  # keep in step with backupCount in console.setup_logging

_MARK = "Turn timing (from the end of your pause): "
_NUM = r"(\d+(?:\.\d+)?)"
_LINE = re.compile(r"(\d{4}-\d{2}-\d{2}) [\d:,.]+ INFO +arvex\.assistant: " + re.escape(_MARK)
                   + rf"text {_NUM} s, (?:reply|first words) (?:{_NUM} s|-), voice {_NUM} s")
_KIND = re.compile(r", kind (chat|tools)\b")  # the brain's turn kind after the voice time (#1962); old lines have none


@dataclass(frozen=True)
class Turn:
    """One spoken turn, in seconds from the end of the pause."""

    day: date
    text: float  # speech to text done
    reply: float | None  # the first words of the answer ready; None when the line had none
    voice: float  # the voice starts: the time to the first word
    kind: str | None = None  # the brain's "chat" or "tools" (#1962); None for skills, the router and older lines


def parse_line(line: str) -> Turn | None:
    """The turn in one log line, or None for any other line (typed turns included)."""
    if _MARK not in line:
        return None
    m = _LINE.match(line)
    if m is None:
        return None
    try:
        day = date.fromisoformat(m.group(1))
    except ValueError:
        return None
    reply = None if m.group(3) is None else float(m.group(3))
    kind = _KIND.search(line, m.end())
    return Turn(day, float(m.group(2)), reply, float(m.group(4)), None if kind is None else kind.group(1))


def log_files(path: Path) -> list[Path]:
    """The log at `path` and its rotated files, oldest first."""
    return [path.with_name(f"{path.name}.{i}") for i in range(LOG_BACKUPS, 0, -1)] + [path]


def read_turns(path: Path) -> list[Turn]:
    """Every turn in the log at `path` and its rotated files. Missing or unreadable files are skipped. Blocking."""
    turns: list[Turn] = []
    for file in log_files(path):
        try:
            with file.open(encoding="utf-8", errors="replace") as f:
                for line in f:
                    if _MARK in line:
                        turn = parse_line(line)
                        if turn is not None:
                            turns.append(turn)
        except FileNotFoundError:
            continue
        except OSError as exc:
            log.warning("Couldn't read %s for reply times (%s)", file.name, type(exc).__name__)
    return turns
