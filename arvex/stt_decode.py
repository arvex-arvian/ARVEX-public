"""Running audio through a loaded Whisper model: the transcript, its confidence and word times. Moved from stt.py
(#1729).

`WhisperTranscriber` (stt.py) inherits `_Decoding`; it loads the model and sets every attribute these methods use.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import math
from typing import NamedTuple, Protocol

import numpy as np

from .stt_words import _build_words, _only_prompt_words, _Words, apply_fixups

log = logging.getLogger("arvex.stt")  # one logger name for speech to text, as before

PARTIAL_MAX_TOKENS = 48  # a 3 s partial holds about 10 words; this keeps a noise-loop decode short


def _supports_hotwords(model) -> bool:
    try:
        params = inspect.signature(model.transcribe).parameters
        return "hotwords" in params or any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
    except (AttributeError, TypeError, ValueError):  # no readable signature: assume the option is there
        return True


class Transcript(NamedTuple):
    text: str
    # 0 to 1, from the raw decode (before fix-ups); 0.0 when nothing was decoded; None from a transcriber
    # that doesn't score (the caller never checks those)
    confidence: float | None


def _confidence(segments) -> float:
    """How sure Whisper was: each segment's own probability times "was this speech", weighted by its length."""
    total = weight = 0.0
    for seg in segments:
        logprob = getattr(seg, "avg_logprob", 0.0)
        quiet = getattr(seg, "no_speech_prob", 0.0)
        p = math.exp(min(0.0, logprob)) * (1.0 - min(1.0, max(0.0, quiet)))
        length = max(getattr(seg, "end", 0.0) - getattr(seg, "start", 0.0), 0.01)
        total += p * length
        weight += length
    return min(1.0, max(0.0, total / weight)) if weight else 0.0


class Transcriber(Protocol):
    async def transcribe(self, audio: np.ndarray, hint: str = "") -> str: ...


class _Decoding:
    @property
    def vocabulary(self) -> list[str]:
        return list(self._words.vocabulary)

    @property
    def fixups(self) -> dict[str, str]:
        return dict(self._words.fixups)

    def set_words(self, vocabulary: list[str], fixups: dict[str, str]) -> None:
        """Use these words from the next decode on. New objects are swapped in, never edited in place."""
        self._words = _build_words(vocabulary, fixups)

    def _run(self, audio: np.ndarray, hint: str, words: _Words, partial: bool = False) -> Transcript:
        options = {}
        if not hint and words.hotwords and self._hotwords_ok:  # the wake check sends its hint alone
            options["hotwords"] = words.hotwords
        if partial:  # quick listening's cheap look at the last few seconds (#1980)
            options.update(without_timestamps=True, max_new_tokens=PARTIAL_MAX_TOKENS)
        segments, _info = self._model.transcribe(
            audio,
            language="en",
            beam_size=1 if partial else self.beam_size,
            vad_filter=False,
            condition_on_previous_text=False,
            initial_prompt=self._prompt(hint, words),
            **options,
        )
        # Segments decode lazily, so GPU errors can surface while joining them.
        done = list(segments)
        return Transcript(" ".join(segment.text.strip() for segment in done).strip(), _confidence(done))

    def _prompt(self, hint: str, words: _Words | None = None) -> str | None:
        """Your vocabulary, so Whisper spells names and accented words the way you mean them.

        A hint (the wake-word check's "ARVEX") is used alone, as before: Whisper can echo prompt
        words on noise, and a list of names there could turn a cough into a wake word.
        """
        if hint:
            return hint
        words = words or self._words
        return words.hotwords + "." if words.hotwords else None

    def warm_up(self) -> None:
        """One second of silence through the model, so the first real sentence isn't the slow one (#1451)."""
        self._decode(np.zeros(16000, dtype=np.float32), "", self._words)

    def _transcribe_sync(self, audio: np.ndarray, hint: str) -> Transcript:
        """Transcribe 16 kHz mono float32 audio in [-1, 1], then correct known mishears."""
        words = self._words  # read once: a set_words() during this decode applies from the next one
        text, confidence = self._decode(audio, hint, words)
        if not hint and words.hotwords and _only_prompt_words(text, words.vocabulary):
            log.info("Dropped a transcript that only repeated the vocabulary list (Whisper on silence or echo)")
            return Transcript("", 0.0)
        if words.fixups and text:
            text = apply_fixups(text, words.fixups)
        return Transcript(text, confidence)

    async def transcribe_scored(self, audio: np.ndarray, hint: str = "") -> Transcript:
        """The text and how sure Whisper was of it (0 to 1)."""
        return await asyncio.to_thread(self._transcribe_sync, audio, hint)

    async def transcribe(self, audio: np.ndarray, hint: str = "") -> str:
        return (await self.transcribe_scored(audio, hint)).text

    def _partial_sync(self, audio: np.ndarray) -> Transcript:
        words = self._words
        text, confidence = self._decode(audio, "", words, partial=True)
        if words.hotwords and _only_prompt_words(text, words.vocabulary):
            return Transcript("", 0.0)  # Whisper echoing the prompt on noise: never counts, never logged
        return Transcript(text, confidence)

    async def transcribe_partial(self, audio: np.ndarray) -> Transcript:
        """A cheap guess at the last few seconds while the user may still be talking (quick listening, #1980):
        beam 1, no timestamps, few tokens, no fix-ups. Same model and decode lock as the final transcript.
        Its text is only compared with the next guess: never log, store or show it."""
        return await asyncio.to_thread(self._partial_sync, audio)

    def _word_times_sync(self, audio: np.ndarray) -> list[tuple[str, float, float]]:
        self.load()
        audio = np.asarray(audio, dtype=np.float32)
        if audio.size == 0:
            return []
        with self._decode_lock:
            segments, _info = self._model.transcribe(audio, language="en", beam_size=self.beam_size,
                                                     vad_filter=False, condition_on_previous_text=False,
                                                     word_timestamps=True)
            return [(w.word.strip(), float(w.start), float(w.end))
                    for segment in segments for w in (segment.words or []) if w.word.strip()]

    async def word_times(self, audio: np.ndarray) -> list[tuple[str, float, float]]:
        """Each word heard in 16 kHz mono float32 `audio`, as (word, start, end) in seconds. No vocabulary
        prompt or fixups: the Short voiceover (#843) only needs the times."""
        return await asyncio.to_thread(self._word_times_sync, audio)
