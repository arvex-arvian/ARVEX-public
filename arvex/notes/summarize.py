"""Turn a meeting transcript into a short structured summary (#357).

One fixed instruction plus the topic and the transcript go to Claude, in a one-shot call with no
persona, memory, history or tools, so nothing in the transcript can make ARVEX do anything. The
transcript is redacted first. With local-only mode, an empty meeting, a failure or a timeout, a rough
keyword list is used instead: a meeting never ends with no result. Nothing here logs the transcript,
the topic or any item: only counts and durations.

This module is only a re-export shim (#1740): the code lives in `summary_model` (shape, limits, cleaning),
`summary_rough` (the local list), `summary_claude` (the call) and `summary_spoken` (what ARVEX says). New code
goes there, not here. Every name that moved is imported back so `from arvex.notes.summarize import X` works.
Tests must patch the module that uses a name (e.g. `summary_claude._ask`, `summary_claude.CALL_TIMEOUT`):
setting it on this shim changes nothing.
"""

from __future__ import annotations

from ..vault.redact import REDACTOR  # noqa: F401
from .messages import (  # noqa: F401
    NOTHING_DECIDED,
    NOTHING_TO_SUMMARISE,
    ROUGH_FAILED,
    ROUGH_LOCAL,
)
from .summary_claude import (  # noqa: F401
    MEETING_SUMMARY_SYSTEM,
    _ask,
    _merge,
    _one_part,
    _parse,
    _render,
    _summarize_with_claude,
    _user_message,
    log,
    split_parts,
    summarize,
)
from .summary_model import (  # noqa: F401
    _BULLET,
    _MARKDOWN,
    CALL_TIMEOUT,
    DEADLINE_SECONDS,
    MAX_ITEM_CHARS,
    MAX_ITEMS,
    MAX_PARTS,
    MAX_SUMMARY_CHARS,
    MAX_TOKENS,
    MAX_TOPIC_CHARS,
    MIN_WORDS,
    PART_CHARS,
    RETRY_MIN_SECONDS,
    SPOKEN_ITEM_WORDS,
    SPOKEN_MAX_ITEMS,
    SPOKEN_MAX_WORDS,
    ActionItem,
    MeetingSummary,
    _clean,
    _clean_items,
    _clean_list,
    _dedupe,
    _dedupe_items,
    _norm,
)
from .summary_rough import _COMMITMENT, _SENTENCE, rough_summary, spoken_words  # noqa: F401
from .summary_spoken import (  # noqa: F401
    _NUMBER_WORDS,
    _cut_words,
    _item_sentences,
    _number,
    _rough_body,
    spoken,
)
from .transcript_lines import TranscriptLine  # noqa: F401
