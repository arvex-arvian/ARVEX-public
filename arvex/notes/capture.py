"""Capture for meeting notes: the mic and the PC's sound, mixed to mono 16 kHz float32 in memory.

`DualCapture` opens only the sources asked for, only on `start()` (call it after a confirmed start),
and closes every one on `stop()`. Audio stays in memory; `AudioKeeper` writes it to disk only when
ARVEX_NOTES_KEEP_AUDIO is on, and only under data/meetings/<meeting>/. Nothing here logs audio.

This module is only a re-export shim (#1740): the code lives in `capture_base` (names, limits, the mixer),
`capture_dual` (`DualCapture`), `capture_keep` (`AudioKeeper`) and `capture_build` (`RouterMicSource`,
`build_capture`). New code goes there, not here. Every name that moved is imported back so
`from arvex.notes.capture import X` works. Tests must patch the module that uses a name (e.g.
`capture_dual.STALL_FRAMES`): setting it on this shim changes nothing.
"""

from __future__ import annotations

from ..config import PROJECT_ROOT, Settings  # noqa: F401
from .capture_base import (  # noqa: F401
    _END,
    _NOTICE_KEY,
    _WANTED,
    MAX_BUFFERED_FRAMES,
    MAX_CHUNK_SECONDS,
    MEETINGS_ROOT,
    STALL_FRAMES,
    AudioSource,
    CaptureUnavailable,
    Source,
    mix_frames,
)
from .capture_build import RouterMicSource, build_capture  # noqa: F401
from .capture_dual import DualCapture, log  # noqa: F401
from .capture_keep import AudioKeeper, meeting_dir  # noqa: F401
from .messages import NOTHING_TO_HEAR, NOTICES  # noqa: F401
