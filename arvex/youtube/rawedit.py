"""Raw clips to a captioned Short (#2083): Dilshan's own talking-head takes, silences and fillers cut.

Each clip's sound is decoded to 16 kHz mono and timed by the local Whisper one clip at a time (so the shared decode
lock is free between clips), `rawedit_cuts` plans the kept stretches, and one ffmpeg call cuts and fits them
(`ffmpeg.FIT`: padded to 1080x1920, never stretched) into `visuals/line-1-raw.mp4` plus `voice.wav`. Then the usual
`edit.make_short` burns in the captions and writes `captions.srt` and `short.mp4`. Every ffmpeg call goes through
`Runner` (below normal priority on Windows by default), so tests need no ffmpeg. Footage, sound and words never leave
the PC, there is no Claude call, nothing is uploaded, and the log gets counts and exception type names only.
"""

from __future__ import annotations

import asyncio
import functools
import logging
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from .cut_model import Clock
from .edit import SHORT_MP4, EditResult, make_short
from .ffmpeg import FfmpegError, Runner, run_ffmpeg
from .plan import ShortFolder
from .rawedit_commands import decode_command, heard_words, render_command, render_graph
from .rawedit_cuts import Piece, keep_spans, rebase, sentences, trim_to
from .rawedit_files import MAX_CLIPS, RawEditError, already_edited, find_clips, fingerprint, new_folder, save
from .review import REVIEW
from .voiceover_audio import TIMER_RATE, VOICE_WAV, WordTimer, _read_wav

log = logging.getLogger(__name__)

CLIP = "line-1-raw.mp4"
MAX_INPUT_SECONDS = 600.0
DECODE_TIMEOUT = 120.0
RENDER_TIMEOUT = 300.0
WHISPER_TIMEOUT = 60.0  # per clip, plus WHISPER_PER_SECOND for each second of it
WHISPER_PER_SECOND = 3.0
LOW_PRIORITY: Runner = functools.partial(run_ffmpeg, low_priority=True)
SAID_NO_CLIPS = "There are no clips in the raw inbox, sir."
SAID_UNREADABLE = "I couldn't read any of the clips, sir."
SAID_NO_SPEECH = "I couldn't hear any speech in the clips, sir."
SAID_TOO_LONG = "Clip {n} is over ten minutes, sir. Trim it or film shorter takes."
SAID_SLOW = "Whisper took too long on the clips, sir."


@dataclass
class RawEditResult:
    folder: ShortFolder
    seconds: float
    used: int  # clips with speech in the edit
    notes: list[str] = field(default_factory=list)  # spoken-safe: clip numbers, never names
    edit: EditResult | None = None
    skipped: bool = False  # these clips were already edited into a finished Short


async def _sound(clip: Path, tmp: Path, runner: Runner) -> np.ndarray:
    """The clip's first sound track as 16 kHz mono samples. Raises FfmpegError, OSError or ValueError when it can't
    be read (no sound track, a broken file)."""
    try:
        await runner(decode_command(clip, tmp), DECODE_TIMEOUT)
        samples, rate = await asyncio.to_thread(lambda: _read_wav(tmp.read_bytes()))
    finally:
        tmp.unlink(missing_ok=True)
    if rate != TIMER_RATE:
        raise ValueError("wrong rate")
    return samples


async def _plan(clips: list[Path], folder: Path, timer: WordTimer, runner: Runner,
                notes: list[str]) -> tuple[list[Piece], int]:
    """The kept pieces of the clips, at most MAX_INPUT_SECONDS of input, and how many clips had speech. A clip that
    can't be read or timed is skipped with a note, and a Whisper timeout ends the list; RawEditError when none can
    be read, the first is too long or Whisper times out before any speech."""
    pieces: list[Piece] = []
    used = unread = 0
    total = 0.0
    for n, clip in enumerate(clips):
        try:
            samples = await _sound(clip, folder / f".hear-{n + 1}.tmp.wav", runner)
        except (FfmpegError, OSError, ValueError) as exc:
            log.warning("Raw edit: clip %d couldn't be read (%s)", n + 1, type(exc).__name__)
            unread += 1
            notes.append(f"I skipped clip {n + 1}: I couldn't read it.")
            continue
        length = samples.size / TIMER_RATE
        if total + length > MAX_INPUT_SECONDS:
            if total == 0:
                raise RawEditError(SAID_TOO_LONG.format(n=n + 1))
            notes.append(f"I only used the clips before clip {n + 1}: there's more than ten minutes of footage.")
            break
        total += length
        try:
            timed = await asyncio.wait_for(timer.word_times(samples), WHISPER_TIMEOUT + WHISPER_PER_SECOND * length)
        except asyncio.TimeoutError:
            # The Whisper thread can't be stopped and still holds the decode lock: the next clip would only queue
            # behind it, so the edit stops here with what it has.
            log.warning("Raw edit: clip %d took too long to transcribe", n + 1)
            if not pieces:
                raise RawEditError(SAID_SLOW) from None
            notes.append(f"I stopped at clip {n + 1}: Whisper took too long.")
            break
        except Exception as exc:  # Whisper's own errors too; one clip failing never ends the edit
            log.warning("Raw edit: clip %d couldn't be transcribed (%s)", n + 1, type(exc).__name__)
            unread += 1
            notes.append(f"I skipped clip {n + 1}: I couldn't transcribe it.")
            continue
        if found := keep_spans(heard_words(timed), length, n):
            used += 1
            pieces += found
    if unread == len(clips):
        raise RawEditError(SAID_UNREADABLE)
    return pieces, used


async def make_raw_edit(inbox: Path, shorts_root: Path, timer: WordTimer, runner: Runner = LOW_PRIORITY,
                        clock: Clock = datetime.now) -> RawEditResult:
    """Edit the clips in `inbox` into a draft Short. A set already edited into a finished Short is skipped
    (`skipped`); a folder a failed run left without `short.mp4` is made again. Raises RawEditError (spoken),
    FfmpegError, EditError or OSError. Never changes a clip, and never uploads or posts anything."""
    now = clock()
    now = now if now.tzinfo else now.astimezone(timezone.utc)
    clips = await asyncio.to_thread(find_clips, inbox, now.timestamp())
    if not clips:
        raise RawEditError(SAID_NO_CLIPS)
    notes: list[str] = []
    if len(clips) > MAX_CLIPS:
        notes.append(f"I used the oldest {MAX_CLIPS} of the {len(clips)} clips in the raw inbox.")
        clips = clips[:MAX_CLIPS]
    raw_from = await asyncio.to_thread(fingerprint, clips)
    existing = await asyncio.to_thread(already_edited, shorts_root, raw_from)
    if existing is not None and (existing.path / SHORT_MP4).is_file():
        return RawEditResult(existing, 0.0, 0, skipped=True)
    if existing is not None:
        folder = existing.path
    else:
        await asyncio.to_thread(shorts_root.mkdir, parents=True, exist_ok=True)
        folder = await asyncio.to_thread(new_folder, shorts_root, now.date())
    try:
        pieces, used = await _plan(clips, folder, timer, runner, notes)
        pieces = trim_to(pieces)
        if not pieces:
            raise RawEditError(SAID_NO_SPEECH)
    except BaseException:
        if existing is None:
            await asyncio.to_thread(_drop_empty, folder)
        raise
    short = ShortFolder(folder)
    await asyncio.to_thread(short.visuals.mkdir, parents=True, exist_ok=True)
    for stale in (SHORT_MP4, REVIEW):  # a redo after a failed run starts as a draft
        (folder / stale).unlink(missing_ok=True)
    seconds = round(sum(p.seconds for p in pieces), 3)
    # Saved before ffmpeg runs, so a failed render leaves a folder the next run finds (`already_edited`) and redoes.
    await asyncio.to_thread(save, folder, shorts_root, sentences(pieces), rebase(pieces), seconds, raw_from, now)
    video, voice = short.visuals / ".raw.tmp.mp4", folder / ".voice.tmp.wav"
    graph = folder / ".raw-graph.tmp.txt"
    try:
        await asyncio.to_thread(graph.write_text, render_graph(pieces), encoding="utf-8")
        await runner(render_command(clips, pieces, graph, video, voice), RENDER_TIMEOUT)
        await asyncio.to_thread(os.replace, video, short.visuals / CLIP)
        await asyncio.to_thread(os.replace, voice, folder / VOICE_WAV)
    finally:
        for tmp in (video, voice, graph):
            tmp.unlink(missing_ok=True)
    edit = await make_short(short, runner)
    log.info("Raw edit: %d of %d clips used, %.1f s", used, len(clips), edit.seconds)
    # make_short's notes too, such as captions that couldn't be burned in
    return RawEditResult(short, edit.seconds, used, [*notes, *edit.notes], edit)


def _drop_empty(folder: Path) -> None:
    """Remove a new folder the run left empty (a failed decode never leaves a half Short behind)."""
    try:
        folder.rmdir()
    except OSError:
        pass
