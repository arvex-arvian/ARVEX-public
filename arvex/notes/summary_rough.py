"""The local rough list for a meeting (#357), moved out of `summarize.py` (#1740).

A keyword list of likely action items, used with local-only mode or when Claude fails. Local, no network,
and it never invents anything.
"""

from __future__ import annotations

import re

from .summary_model import MAX_ITEMS, ActionItem, MeetingSummary, _clean, _dedupe_items
from .transcript_lines import TranscriptLine

_COMMITMENT = re.compile(
    r"\b(?:i'?ll|i will|i'm going to|i am going to|we need to|we should|we have to|we must|"
    r"action item|to-?do|remember to|don'?t forget|follow up|follow-up|make sure|"
    r"please send|by (?:monday|tuesday|wednesday|thursday|friday|tomorrow|next week))\b",
    re.IGNORECASE,
)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def spoken_words(lines: list[TranscriptLine]) -> int:
    return sum(len(line.text.split()) for line in lines if not line.gap)


def rough_summary(lines: list[TranscriptLine], *, failed: bool = False) -> MeetingSummary:
    """A keyword list of likely action items. Local, no network, and it never invents anything."""
    items: list[ActionItem] = []
    for line in lines:
        if line.gap:
            continue
        for sentence in _SENTENCE.split(line.text):
            if _COMMITMENT.search(sentence):
                what = _clean(sentence)
                if what:
                    items.append(ActionItem(what))
    return MeetingSummary("", action_items=_dedupe_items(items)[:MAX_ITEMS], rough=True, failed=failed)
