"""The text side of chat notes: the transcript sent for a note, and a note cleaned and formatted.

Moved out of `summaries.py` (#1732); `arvex.summaries` imports every name here back, so old imports work.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass

from .memory import clean_fact, looks_secret

MAX_SUMMARY_CHARS = 300
MAX_TRANSCRIPT_CHARS = 6000
MIN_EXCHANGES = 2

_STAMP = re.compile(r"^\[[^\]]*\] ")


@dataclass(frozen=True)
class Summary:
    text: str
    created_at: str


def exchanges(history: list[dict]) -> int:
    """User messages that are plain text; tool results (list content) are not exchanges."""
    return sum(1 for m in history if m.get("role") == "user" and isinstance(m.get("content"), str))


def transcript(history: list[dict], user_name: str) -> str | None:
    """The history as ``Name: ...`` lines for the summary call, or None if it is too short."""
    if exchanges(history) < MIN_EXCHANGES:
        return None
    lines = []
    for message in history:
        content = message.get("content")
        if not isinstance(content, str):
            continue
        if message.get("role") == "user":
            lines.append(f"{user_name}: {_STAMP.sub('', content, count=1)}")
        else:
            lines.append(f"ARVEX: {content}")
    return "\n".join(lines)[-MAX_TRANSCRIPT_CHARS:]


def clean_summary(text: str) -> str:
    """One short line, or '' if it looks like it holds a secret."""
    text = clean_fact(text)[:MAX_SUMMARY_CHARS].rstrip()
    return "" if looks_secret(text) else text


def format_line(summary: Summary) -> str:
    try:
        day = dt.datetime.fromisoformat(summary.created_at).strftime("%A %d %B")
    except ValueError:
        day = "Earlier"
    return f"- {day}: {clean_fact(summary.text)}"
