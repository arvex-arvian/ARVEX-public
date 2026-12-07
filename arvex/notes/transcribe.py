"""Meeting notes: cut the mixed audio into chunks and turn them into transcript lines, all on this PC.

Audio only ever exists as in-memory chunks that are dropped after they are decoded. Timestamps come
from the number of audio frames seen, not the clock, so they are exact in tests and only approximate
in real life (a source that drifts has frames dropped by the capture). Nothing here logs speech: only
counts and durations. Nothing here touches the network or the disk.

This module is only a re-export shim (#1740): the code lives in `transcript_lines` (chunks, lines, cutting the
audio) and `transcript_worker` (decoding). New code goes there, not here. Every name that moved is imported back
so `from arvex.notes.transcribe import X` works. Tests must patch the module that uses a name (e.g.
`transcript_worker._gap`): setting it on this shim changes nothing.
"""

from __future__ import annotations

from ..audio import FRAME_SAMPLES, FRAME_SECONDS, SegmenterConfig, SpeechSegmenter  # noqa: F401
from ..stt import Transcriber  # noqa: F401
from .capture_base import MAX_CHUNK_SECONDS  # noqa: F401
from .capture_dual import DualCapture  # noqa: F401
from .capture_keep import AudioKeeper  # noqa: F401
from .transcript_lines import SAMPLE_RATE, Chunk, TranscriptLine, _gap, clock_text, timed_chunks  # noqa: F401
from .transcript_worker import (  # noqa: F401
    DECODE_TIMEOUT_SECONDS,
    MAX_BACKLOG_SECONDS,
    TranscriptWorker,
    log,
)
