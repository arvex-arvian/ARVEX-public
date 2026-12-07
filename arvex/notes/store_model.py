"""Saved meeting notes: names, the index row and the Markdown file (#358), moved out of `store.py` (#1740).

The file holds the title, the summary sections and the full transcript. The index row (table ``meetings``)
holds what a voice question needs, never the transcript. Nothing here logs transcript text.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime

from .summary_model import MeetingSummary
from .transcript_lines import TranscriptLine

SLUG_CHARS = 40
FALLBACK_SLUG = "meeting"
MAX_COPIES = 1000  # `-2` ... `-1000` for the same minute and name; more than that is a bug, not a meeting
ROUGH_LABEL = "rough, not summarized"
_SECONDS = "%Y-%m-%dT%H:%M:%S"
_NOT_SLUG = re.compile(r"[^a-z0-9]+")


def slugify(topic: str) -> str:
    """Only ``[a-z0-9-]``, at most 40 characters, never empty, never starting or ending with a dash."""
    slug = _NOT_SLUG.sub("-", topic.lower()).strip("-")[:SLUG_CHARS].strip("-")
    return slug or FALLBACK_SLUG


@dataclass(frozen=True)
class SavedMeeting:
    file: str  # bare file name inside the meetings folder
    topic: str
    slug: str
    start: datetime
    end: datetime
    local_only: bool
    action_items: int
    summary: MeetingSummary


def _matches(slug: str, wanted: str) -> bool:
    # "stand up" (as heard) finds "standup", and "budget" finds "budget-review"
    return slug.replace("-", "") == wanted.replace("-", "") or set(wanted.split("-")) <= set(slug.split("-"))


def known(slugs: set[str], name: str) -> bool:
    """True if ``name`` would find a saved meeting among ``slugs`` (no disk, safe to call while matching)."""
    wanted = slugify(name)
    return any(_matches(s, wanted) for s in slugs)


def _meeting(row) -> SavedMeeting:
    return SavedMeeting(
        file=row["file"], topic=row["topic"], slug=row["slug"],
        start=datetime.strptime(row["start_at"], _SECONDS), end=datetime.strptime(row["end_at"], _SECONDS),
        local_only=bool(row["local_only"]), action_items=int(row["action_items"]),
        summary=MeetingSummary.from_dict(json.loads(row["summary_json"])))


def _bullets(values: list[str], empty: str = "None.") -> list[str]:
    return [f"- {v}" for v in values] or [empty]


def render(topic: str, start: datetime, end: datetime, summary: MeetingSummary,
           lines: list[TranscriptLine]) -> str:
    """The Markdown file: title and date, Summary, Decisions, Action items, Blockers, my commitments, transcript."""
    title = " ".join(topic.split()) or "Meeting"
    items = []
    for a in summary.action_items:
        owner = f" ({a.who}" + (f", due {a.when})" if a.when else ")") if a.who else ""
        due = f" (due {a.when})" if a.when and not a.who else ""
        items.append(f"{a.what}{owner}{due}")
    summary_text = ROUGH_LABEL if summary.rough else (summary.summary or "None.")
    out = [
        f"# {title}", "",
        f"{start:%A %d %B %Y}, {start:%H:%M} to {end:%H:%M}", "",
        "## Summary", "", summary_text, "",
        "## Decisions", "", *_bullets(list(summary.decisions)), "",
        "## Action items", "", *_bullets(items), "",
        "## Blockers", "", *_bullets(list(summary.blockers)), "",
        "## Things I said I'd do", "", *_bullets(list(summary.my_commitments)), "",
        "## Transcript", "", *[line.render() for line in lines], "",
    ]
    return "\n".join(out)
