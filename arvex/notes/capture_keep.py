"""Debug-only meeting audio on disk, moved out of `capture.py` (#1740).

`AudioKeeper` writes audio to disk only when ARVEX_NOTES_KEEP_AUDIO is on, and only under
data/meetings/<meeting>/. Nothing here logs audio.
"""

from __future__ import annotations

import logging
import re
import wave
from pathlib import Path

import numpy as np

from .capture_base import MEETINGS_ROOT

log = logging.getLogger("arvex.notes.capture")  # the same logger name as before the split


class AudioKeeper:
    """Debug only (ARVEX_NOTES_KEEP_AUDIO=1): writes each chunk as a .wav under data/meetings/<meeting>/."""

    def __init__(self, meeting: str, root: Path = MEETINGS_ROOT) -> None:
        self.folder = meeting_dir(root, meeting)
        self._count = 0
        log.warning("Keeping meeting audio under %s (ARVEX_NOTES_KEEP_AUDIO is on)", self.folder)

    def save(self, audio: np.ndarray) -> None:
        self._count += 1
        path = self.folder / f"chunk-{self._count:04d}.wav"
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2")
            with wave.open(str(path), "wb") as out:
                out.setnchannels(1)
                out.setsampwidth(2)
                out.setframerate(16_000)
                out.writeframes(pcm.tobytes())
        except OSError as exc:
            log.warning("Couldn't keep a chunk of meeting audio: %s", exc)


def meeting_dir(root: Path, meeting: str) -> Path:
    """`root/<slug>`, where the slug is reduced to [a-z0-9-] (max 40), and never outside `root`."""
    slug = re.sub(r"[^a-z0-9]+", "-", meeting.lower()).strip("-")[:40].strip("-") or "meeting"
    folder = (root / slug).resolve()
    if root.resolve() not in folder.parents:
        raise ValueError(f"meeting folder outside {root}")
    return folder
