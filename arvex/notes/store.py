"""Saved meeting notes (#358): one Markdown file per meeting in ``data/meetings/``, plus an index row.

The file holds the title, the summary sections and the full transcript. The index row (table ``meetings``)
holds what a voice question needs: topic, start, end, local only, the number of action items and the
summary itself, never the transcript. Everything stays on this PC: no upload, no sync. Audio is only kept
for debugging (``ARVEX_NOTES_KEEP_AUDIO=1``), as ``*.wav`` files in ``data/meetings/<YYYYMMDD-HHMM-slug>/``.

This module is only a re-export shim (#1740): the code lives in `store_model` (names, the row, the Markdown
file), `store_notes` (`MeetingNotes`: save and find) and `store_delete` (deleting, #360). New code goes there,
not here. Every name that moved is imported back so `from arvex.notes.store import X` works. Tests must patch
the module that uses a name (e.g. `store_notes.MAX_COPIES`): setting it on this shim changes nothing.
"""

from __future__ import annotations

from ..store import Store  # noqa: F401
from .store_delete import log  # noqa: F401
from .store_model import (  # noqa: F401
    _NOT_SLUG,
    _SECONDS,
    FALLBACK_SLUG,
    MAX_COPIES,
    ROUGH_LABEL,
    SLUG_CHARS,
    SavedMeeting,
    _bullets,
    _matches,
    _meeting,
    known,
    render,
    slugify,
)
from .store_notes import MeetingNotes  # noqa: F401
from .summary_model import MeetingSummary  # noqa: F401
from .summary_rough import spoken_words  # noqa: F401
from .transcript_lines import TranscriptLine  # noqa: F401
