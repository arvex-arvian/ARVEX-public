"""ARVEX's own voiceprint for `OwnVoiceFilter`: the voiceprint check, and loading, saving and comparing the prints.

Moved out of `ownvoice.py` (#1732) as a base class, so `OwnVoiceFilter` keeps every method and property it had.
`arvex.ownvoice` imports the module-level names back, so old imports work.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from pathlib import Path

import numpy as np

from .audio import SAMPLE_RATE
from .voiceid import EMBEDDING_FILE, PROFILE, SpeakerVerifier, _write_atomic

log = logging.getLogger("arvex.ownvoice")  # moved code keeps logging under its old name

VOICE_FILE = "voice.txt"  # which voice the stored embedding was made from


def _unit(vector: np.ndarray) -> np.ndarray | None:
    vector = np.asarray(vector, dtype=np.float32).reshape(-1)
    norm = float(np.linalg.norm(vector))
    if vector.size == 0 or not np.isfinite(norm) or norm == 0.0:
        return None
    return vector / norm


class OwnVoiceprint:
    async def _shared_echo(self, audio: np.ndarray, embedding: Callable[[], Awaitable[np.ndarray | None]]) -> bool:
        vector = await embedding()
        return await asyncio.to_thread(self.voice_echo, audio, vector)  # no vector: made here

    def voice_echo(self, audio: np.ndarray, vector: np.ndarray | None = None) -> bool:
        """True if `audio` sounds like ARVEX's voice and not better like Dilshan's. Blocking; False on any error.

        `vector` is a voiceprint of the clip made already; without it the clip is embedded here.
        """
        try:
            if not self._voice_ready() or self._arvex is None:
                return False
            heard = _unit(self._embed(audio) if vector is None else vector)
            if heard is None:
                return False
            arvex = float(heard @ self._arvex)
            if arvex < self.config.arvex_threshold:
                return False
            dilshan = self._dilshan_embedding()
            return dilshan is None or float(heard @ dilshan) <= arvex
        except Exception:
            self._warn_once("The voiceprint check failed; using the text check alone.")
            return False

    # --- ARVEX's own voiceprint -------------------------------------------
    @property
    def has_verifier(self) -> bool:
        return self._verifier is not None and self._voice_dir is not None

    @property
    def verifier(self) -> SpeakerVerifier | None:
        """The speaker model, shared with guided enrolment so torch loads once (it serialises its own calls)."""
        return self._verifier

    @property
    def voice_dir(self) -> Path | None:
        return Path(self._voice_dir) if self._voice_dir is not None else None

    def _voice_ready(self) -> bool:
        """The voiceprint belongs to the voice speaking now, and that voice isn't Dilshan's own."""
        return (self.has_verifier and self._ready_key is not None and self._ready_key == self._voice_key
                and not _is_clone(self._voice_key))

    def set_voice(self, key: str) -> None:
        """The voice ARVEX speaks with changed: the old voiceprint stops counting at once."""
        self._voice_key = key

    def _load_saved(self, folder: Path, key: str) -> bool:
        try:
            if (folder / VOICE_FILE).read_text(encoding="utf-8").strip() != key:
                return False
            vector = _unit(np.load(folder / EMBEDDING_FILE))
        except (OSError, ValueError):
            return False
        if vector is None:
            return False
        self._arvex, self._ready_key = vector, key
        return True

    @staticmethod
    def _save(folder: Path, key: str, vector: np.ndarray) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        _write_atomic(folder / EMBEDDING_FILE, lambda handle: np.save(handle, vector))
        _write_atomic(folder / VOICE_FILE, lambda handle: handle.write(key.encode("utf-8")))  # last, so it wins

    def _embed(self, audio: np.ndarray) -> np.ndarray:
        with self._lock:
            return self._verifier.embed(np.asarray(audio, dtype=np.float32), SAMPLE_RATE)

    def _dilshan_embedding(self) -> np.ndarray | None:
        path = Path(self._voice_dir) / PROFILE / EMBEDDING_FILE
        try:
            stamp = path.stat().st_mtime_ns
        except OSError:
            self._dilshan = None
            return None
        if self._dilshan is None or self._dilshan[0] != stamp:
            try:
                self._dilshan = (stamp, _unit(np.load(path)))
            except (OSError, ValueError):
                self._dilshan = (stamp, None)
        return self._dilshan[1]

    def _warn_once(self, message: str) -> None:
        if not self._warned:
            self._warned = True
            log.debug(message)


def _is_clone(key: str) -> bool:
    return key.split(":", 1)[0] == "clone"
