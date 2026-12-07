"""Nova's long-video voice (#1114): one Edge take per chapter, joined into `voice.wav`, plus `words.json` and
`timeline.json`.

`timeline.json` is the one source for the scene cuts, the description's chapters and the captions: chapter `n`
starts where its voice starts and ends where the next chapter starts (so the 0.6 s gap belongs to the chapter
before it), and the last one ends with the voice. `reveals` are seconds from the chapter's own start. The length is
checked right after voicing, before the expensive render.

The errors and the timeline model live in `longtimeline.py` (#1769) and are re-exported here.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
from collections.abc import Callable
from pathlib import Path

import numpy as np

from .ffmpeg import FfmpegError, Runner, run_ffmpeg
from .longscript import chapters_of
from .longtimeline import (  # noqa: F401  (moved in #1769; re-exported so old imports keep working)
    VERSION,
    ChapterTime,
    LongVideoError,
    LongVideoRejected,
    Timeline,
    read_timeline,
)
from .voiceover import (
    LOUDNORM,
    LOUDNORM_TIMEOUT,
    RATE,
    Synthesizer,
    VoiceoverFailed,
    WordTimer,
    _decode,
    _speak_edge,
    _time_line,
    _wav_bytes,
)
from .words import WORDS_JSON, Word, align, script_words, to_json, write_words

log = logging.getLogger(__name__)

VOICE_WAV = "voice.wav"
TIMELINE = "timeline.json"
TMP_DIR = ".longvoice-tmp"
GAP_SECONDS = 0.6  # silence between two chapters
MIN_SECONDS, MAX_SECONDS = 300.0, 480.0  # 5:00 to 8:00
MIN_CHAPTER_SECONDS = 10.0  # YouTube only shows chapters of 10 seconds or more
ENTRANCE, REVEAL, EXIT = 1.5, 0.6, 0.4  # a scene's motion windows, in seconds (see scenes.plan_windows)


MIN_CHAPTER_WORDS = 40  # about 16 seconds of Nova's voice: what the hint asks for after a chapter under 10 s


def length_hint(seconds: float) -> str:
    """The prompt line after a voice outside 5:00 to 8:00: by how much the next script should change."""
    if seconds > MAX_SECONDS:
        part = int(100 - MAX_SECONDS / seconds * 100) + 5
        return (f"The last script took {_minutes(seconds)} to speak, over the 8-minute limit: write this one about "
                f"{part}% shorter, with fewer spoken words in every chapter.")
    if seconds < MIN_SECONDS and seconds > 0:
        part = int(MIN_SECONDS / seconds * 100 - 100) + 5
        return (f"The last script took {_minutes(seconds)} to speak, under the 5-minute minimum: write this one "
                f"about {part}% longer, with more spoken words in every chapter.")
    return ""


def _minutes(seconds: float) -> str:
    whole = int(seconds)
    return f"{whole // 60} minutes {whole % 60}"


def check_length(timeline: Timeline) -> None:
    """Raises LongVideoRejected, with a line to speak and a hint for the next script, when the voice is outside
    5:00 to 8:00 or a chapter < 10 s."""
    if timeline.seconds > MAX_SECONDS:
        raise LongVideoRejected(f"The voice came out at {_minutes(timeline.seconds)}, over the 8-minute limit. "
                                "Nothing was rendered. Ask again and I'll write it shorter.",
                                length_hint(timeline.seconds))
    if timeline.seconds < MIN_SECONDS:
        raise LongVideoRejected(f"The voice came out at {_minutes(timeline.seconds)}, under the 5-minute minimum. "
                                "Nothing was rendered. Ask again and I'll write it longer.",
                                length_hint(timeline.seconds))
    short = [c for c in timeline.chapters if c.seconds < MIN_CHAPTER_SECONDS]
    if short:
        raise LongVideoRejected(f"Chapter {short[0].n + 1} is only {int(short[0].seconds)} seconds, under the 10 "
                                "YouTube needs. Nothing was rendered. Ask again and I'll write it longer.",
                                f"In the last script chapter {short[0].n + 1} took only {int(short[0].seconds)} "
                                f"seconds to speak: give every chapter at least {MIN_CHAPTER_WORDS} spoken words.")


def _reveals(kind: str, data: object, words: list[Word], start: float, end: float) -> tuple[float, ...]:
    """When each step of a `steps` chapter appears: near where Nova gets to it, never before the entrance is over and
    always room for the next one and the exit."""
    steps = data.get("steps") if isinstance(data, dict) else None
    if kind != "steps" or not isinstance(steps, list) or not steps or not words:
        return ()
    out: list[float] = []
    last_ok = (end - start) - EXIT - REVEAL
    for i in range(len(steps)):
        spoken = words[int(len(words) * i / len(steps))].start - start
        at = max(spoken, ENTRANCE + i * REVEAL)
        if out:
            at = max(at, out[-1] + REVEAL)
        if at > last_ok:
            break
        out.append(round(at, 3))
    return tuple(out)


async def voice_chapters(script: dict, folder: Path, edge: Synthesizer, *, timer: WordTimer | None = None,
                         runner: Runner = run_ffmpeg, voice: str = "edge",
                         progress: Callable[[str], None] | None = None) -> Timeline:
    """Speak every chapter's `say` with the Edge voice into `folder/voice.wav`, write `words.json` and
    `timeline.json`, and return the timeline. Raises LongVideoError for a voice that failed (the files already
    there stay as they were). The length is not checked here: call `check_length`."""
    chapters = chapters_of(script)
    if not chapters:
        raise LongVideoError("the script has no chapters")
    tmp = folder / TMP_DIR
    await asyncio.to_thread(shutil.rmtree, tmp, True)
    tmp.mkdir(parents=True)
    try:
        gap = np.zeros(int(RATE * GAP_SECONDS), dtype=np.float32)
        parts: list[np.ndarray] = []
        words: list[Word] = []
        times: list[ChapterTime] = []
        timings: set[str] = set()
        t = 0.0
        for n, chapter in enumerate(chapters):
            if progress:
                progress(f"voicing {n + 1}/{len(chapters)}")
            say = " ".join(str(chapter.get("say") or "").split())
            if not say:
                raise LongVideoError(f"chapter {n + 1} has nothing to say")
            try:
                (clip,) = await _speak_edge(edge, [say])
                samples = await _decode(clip, n, tmp, runner)
                timed, how = await _time_line(clip, samples, timer)
            except VoiceoverFailed as exc:
                raise LongVideoError(str(exc)) from None
            if parts:
                parts.append(gap)
                t += GAP_SECONDS
            span = samples.size / RATE
            aligned = align(script_words(say), timed, t, t + span)
            timings.add(how)
            words += aligned
            times.append(ChapterTime(n, str(chapter.get("kind")), str(chapter.get("title") or ""), t, t + span,
                                     _reveals(str(chapter.get("kind")), chapter.get("data"), aligned, t, t + span)))
            parts.append(samples)
            t += span
        # a chapter runs until the next one starts; the last runs to the end of the voice
        times = [ChapterTime(c.n, c.kind, c.title, c.start, times[i + 1].start if i + 1 < len(times) else t,
                             _fit(c.reveals, (times[i + 1].start if i + 1 < len(times) else t) - c.start))
                 for i, c in enumerate(times)]
        raw = tmp / "voice.raw.wav"
        await asyncio.to_thread(raw.write_bytes, _wav_bytes(np.concatenate(parts), RATE))
        out, normalised = tmp / VOICE_WAV, True
        try:
            await runner(["-i", str(raw), "-af", LOUDNORM, "-ar", str(RATE), "-ac", "1", "-c:a", "pcm_s16le",
                          str(out)], LOUDNORM_TIMEOUT)
            if not out.is_file():
                raise FfmpegError("ffmpeg made no file")
        except FfmpegError as exc:
            log.warning("Long video: loudness not set (%s); keeping the raw voice", exc)
            normalised, out = False, raw
        timing = next(h for h in ("estimate", "whisper", "edge") if h in timings)
        os.replace(out, folder / VOICE_WAV)
        write_words(folder / WORDS_JSON, to_json(folder.name, voice, timing, t, RATE, normalised, words))
        timeline = Timeline(t, tuple(times))
        write_words(folder / TIMELINE, timeline.to_json())
        return timeline
    finally:
        await asyncio.to_thread(shutil.rmtree, tmp, True)


def _fit(reveals: tuple[float, ...], seconds: float) -> tuple[float, ...]:
    """Reveals that still fit once the chapter runs on into the gap."""
    return tuple(r for r in reveals if r <= seconds - EXIT - REVEAL)
