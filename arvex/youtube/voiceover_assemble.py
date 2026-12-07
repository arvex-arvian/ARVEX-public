"""Joining the spoken lines of a Short into `voice.wav` and `words.json` (#843), split out of `voiceover.py`
(#1767). `from arvex.youtube.voiceover import X` still works for every name here."""

from __future__ import annotations

import asyncio
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .ffmpeg import FfmpegError, Runner
from .voiceover_audio import (
    RATE,
    RAW_WAV,
    VOICE_WAV,
    VoiceoverFailed,
    WordTimer,
    _Clip,
    _decode,
    _time_line,
    _wav_bytes,
)
from .words import WORDS_JSON, Word, align, script_words, to_json, write_words

log = logging.getLogger("arvex.youtube.voiceover")  # the same logger name as before the split

PAUSE_SECONDS = 0.30  # between spoken lines
LOUDNORM_TIMEOUT = 60.0
LOUDNORM = "loudnorm=I=-14:TP=-1:LRA=11"
MAX_SECONDS = 60.0  # Shorts here are at most 60 s


@dataclass(frozen=True)
class Voiceover:
    path: Path
    words: list[Word]
    voice: str  # "own" | "edge"
    timing: str  # "edge" | "whisper" | "estimate" (the weakest used on any line)
    normalised: bool
    seconds: float
    take: str = ""  # the one-take Edge try: "ok", "failed" (the older order spoke it), "" (not tried)
    speakers: dict[str, str] = field(default_factory=dict)  # a dialogue (#1108): speaker name -> Edge voice id


async def _assemble(clips: list[_Clip], voice: str, folder: Path, tmp: Path, timer: WordTimer | None,
                    runner: Runner, take: str = "", speakers: list[str] | None = None,
                    voice_ids: dict[str, str] | None = None) -> Voiceover:
    pause = np.zeros(int(RATE * PAUSE_SECONDS), dtype=np.float32)
    parts: list[np.ndarray] = []
    words: list[Word] = []
    word_speakers: list[str] = []  # a dialogue: the speaker of each word in `words`
    timings: set[str] = set()
    t = 0.0
    for n, clip in enumerate(clips, 1):
        samples = clip.samples if clip.samples is not None else await _decode(clip, n, tmp, runner)
        if parts:
            parts.append(pause)
            t += pause.size / RATE
        timed, how = await _time_line(clip, samples, timer)
        timings.add(how)
        span = samples.size / RATE
        said = align(script_words(clip.text), timed, t, t + span)
        words += said
        if speakers is not None:
            word_speakers += [speakers[n - 1]] * len(said)
        parts.append(samples)
        t += span
    if t > MAX_SECONDS:
        raise VoiceoverFailed(f"the voiceover runs {t:.0f} seconds, over {MAX_SECONDS:.0f}")
    raw = tmp / RAW_WAV
    await asyncio.to_thread(raw.write_bytes, _wav_bytes(np.concatenate(parts), RATE))
    out = tmp / VOICE_WAV
    normalised = True
    try:
        await runner(["-i", str(raw), "-af", LOUDNORM, "-ar", str(RATE), "-ac", "1", "-c:a", "pcm_s16le", str(out)],
                     LOUDNORM_TIMEOUT)
        if not out.is_file():
            raise FfmpegError("ffmpeg made no file")
    except FfmpegError as exc:
        log.warning("Short voiceover: loudness not set (%s); keeping the raw voice", exc)
        normalised = False
        out = raw
    timing = next(h for h in ("estimate", "whisper", "edge") if h in timings)
    result = Voiceover(folder / VOICE_WAV, words, voice, timing, normalised, t, take, dict(voice_ids or {}))
    os.replace(out, result.path)
    write_words(folder / WORDS_JSON, to_json(folder.name, voice, timing, t, RATE, normalised, words,
                                             word_speakers if speakers is not None else None, voice_ids))
    return result
