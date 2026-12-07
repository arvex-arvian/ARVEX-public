# Accent check: decode the recordings with each Whisper model, score them and pick one.
# Part of arvex/accent.py (#1728).

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

import numpy as np

from .accent_score import MAX_SECONDS_PER_SENTENCE, TIE_POINTS, _percent, score

log = logging.getLogger("arvex.accent")


# ---------------------------------------------------------------- the check

@dataclass
class Clip:
    index: int
    expected: str  # the line as it was shown when recorded
    audio: np.ndarray


@dataclass
class Result:
    expected: str
    heard: str


class Transcriber(Protocol):
    model_name: str
    device: str
    vocabulary: list[str]
    fixups: dict[str, str]

    def load(self) -> None: ...
    async def transcribe(self, audio: np.ndarray, hint: str = "") -> str: ...


@dataclass
class ModelRow:
    model: str
    loaded: bool = True
    note: str = ""
    device: str = ""
    wer: float = 0.0  # no vocabulary, no fix-ups
    wer_prompt: float = 0.0  # with them: how ARVEX really runs
    sec: float = 0.0  # average seconds per sentence, with them
    results: list[Result] = field(default_factory=list)  # the with-vocabulary pass


async def run_check(clips: list[Clip], models: list[str], make: Callable[[str], Transcriber],
                    vocabulary: list[str], fixups: dict[str, str], clock: Callable[[], float] = time.perf_counter,
                    progress: Callable[[str], None] = lambda _msg: None) -> list[ModelRow]:
    """Decode every clip with each model, without and then with the vocabulary and fix-ups.

    One load per model. A model that can't load, or that `stt.py` quietly swapped for base.en, is
    marked as not loaded so its numbers never appear under the wrong name.
    """
    rows = []
    for name in models:
        progress(f"{name}: loading...")
        row = ModelRow(name)
        try:
            transcriber = make(name)
            await asyncio.to_thread(transcriber.load)
            if transcriber.model_name != name:
                row.loaded, row.note = False, f"didn't load (ARVEX would have used {transcriber.model_name})"
            else:
                row.device = transcriber.device
                await _score_model(row, transcriber, clips, vocabulary, fixups, clock, progress)
        except Exception as exc:  # a download or decode failure on one model must not lose the others
            log.debug("Accent check of %s failed", name, exc_info=True)
            row.loaded, row.note = False, f"didn't run ({type(exc).__name__})"
        rows.append(row)
    return rows


async def _score_model(row: ModelRow, t: Transcriber, clips: list[Clip], vocabulary: list[str],
                       fixups: dict[str, str], clock: Callable[[], float], progress: Callable[[str], None]) -> None:
    for with_prompt in (False, True):
        t.vocabulary, t.fixups = (vocabulary, fixups) if with_prompt else ([], {})
        if clips and not with_prompt:
            await t.transcribe(clips[0].audio)  # warm-up, not timed
        errors = words = 0
        seconds = 0.0
        results = []
        for clip in clips:
            start = clock()
            heard = await t.transcribe(clip.audio)
            seconds += clock() - start
            e, w = score(clip.expected, heard)
            errors, words = errors + e, words + w
            results.append(Result(clip.expected, heard))
        percent = _percent(errors, words)
        progress(f"{row.model}: {'with' if with_prompt else 'without'} vocabulary {percent:.1f}% WER")
        if with_prompt:
            row.wer_prompt, row.results = percent, results
            row.sec = seconds / len(clips) if clips else 0.0
        else:
            row.wer = percent


def recommend(rows: list[ModelRow], max_seconds: float = MAX_SECONDS_PER_SENTENCE) -> str | None:
    """The most accurate model that decodes fast enough; the faster one on a tie. None if none is fast enough."""
    fast = [r for r in rows if r.loaded and r.sec <= max_seconds]
    if not fast:
        return None
    best = min(r.wer_prompt for r in fast)
    return min((r for r in fast if r.wer_prompt <= best + TIE_POINTS), key=lambda r: (r.sec, r.wer_prompt)).model
