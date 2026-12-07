"""Cutting a Sunday Short from the long video (#1115), moved out of `cut.py` (#1766).

One clip `visuals/line-1-cut.mp4` (the 16:9 scene fills the width in the middle over a blurred copy of itself, so
the corner host and the on-screen text stay whole), `voice.wav` (the long video's own audio for that span, 30 ms
fades), `words.json` re-based to 0, `script.json` (`kind: "cut"`, `channel: "nova"`), then `edit.make_short` burns
the captions and the on-screen hook into `short.mp4`. Every ffmpeg call goes through `Runner`, so tests need no
ffmpeg. Nothing here uploads or posts.
"""

from __future__ import annotations

import asyncio
import json
import math
import os
from datetime import date, datetime, timezone
from pathlib import Path

from . import styles
from .cut_find import already_cut, sentences
from .cut_model import (
    _UNSAFE,
    CLIP,
    CUT_TIMEOUT,
    FADE,
    LEAD_PAD,
    RATE,
    REFRAME,
    TAIL_PAD,
    Brain,
    Clock,
    CutError,
    CutResult,
    LongSource,
    Pick,
    Sentence,
    _write_atomic,
)
from .cut_pick import pick
from .edit import SHORT_MP4, make_short
from .ffmpeg import FPS, Runner, run_ffmpeg
from .plan import SCRIPT, ShortFolder
from .review import REVIEW, file_sha256
from .voiceover import VOICE_WAV
from .words import WORDS_JSON, Word, to_json, write_words


def _frames(seconds: float, up: bool) -> float:
    n = round(seconds * FPS, 6)
    return (math.ceil(n) if up else math.floor(n)) / FPS


def cut_points(words: list[Word], first_word: int, last_word: int) -> tuple[float, float]:
    """(start, end) in the long video: 0.15 s before the first word and 0.25 s after the last, never into the
    neighbouring word, on the 1/30 s grid where that doesn't cross a neighbour."""
    first, last = words[first_word], words[last_word]
    start = _frames(max(0.0, first.start - LEAD_PAD), up=False)
    if first_word > 0:
        start = max(start, min(words[first_word - 1].end, first.start))
    end = _frames(last.end + TAIL_PAD, up=True)
    if last_word + 1 < len(words):
        end = min(end, max(words[last_word + 1].start, last.end))
    return round(start, 3), round(max(end, last.end), 3)


def rebased(words: list[Word], first_word: int, last_word: int, start: float, end: float) -> list[Word]:
    """The words of the cut with times counted from its start."""
    length = end - start
    return [Word(w.word, round(min(max(w.start - start, 0.0), length), 3),
                 round(min(max(w.end - start, 0.0), length), 3)) for w in words[first_word:last_word + 1]]


def reframe_command(video: Path, start: float, end: float, out: Path) -> list[str]:
    """ffmpeg arguments for the silent 1080x1920, 30 fps clip of `start`..`end`."""
    return ["-ss", f"{start:.3f}", "-t", f"{end - start:.3f}", "-i", str(video), "-filter_complex", REFRAME,
            "-map", "[v]", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-movflags", "+faststart",
            str(out)]


def audio_command(video: Path, start: float, end: float, out: Path) -> list[str]:
    """ffmpeg arguments for the long video's own audio over the same span, with a 30 ms fade in and out."""
    length = end - start
    return ["-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(video), "-vn", "-af",
            f"afade=t=in:d={FADE},afade=t=out:st={max(0.0, length - FADE):.3f}:d={FADE}",
            "-ac", "1", "-ar", str(RATE), "-c:a", "pcm_s16le", str(out)]


def slugify(topic: str) -> str:
    return _UNSAFE.sub("-", topic.lower()).strip("-")[:40].strip("-") or "tip"


def new_folder(root: Path, day: date, topic: str) -> Path:
    base = f"{day.isoformat()}-nova-cut-{slugify(topic)}"
    for n in range(1, 100):
        path = root / (base if n == 1 else f"{base}-{n}")
        try:
            path.mkdir(parents=True, exist_ok=False)
        except FileExistsError:
            continue
        return path
    raise CutError("I couldn't make a folder for the Short.")


def cut_facts(src: LongSource, chapters: set[int]) -> list[dict]:
    """The long video's sourced facts for the chapters the cut covers (one without an http(s) source is left out)."""
    out = []
    for f in src.facts:
        url = f.get("url")
        if f.get("chapter") in chapters and isinstance(url, str) and url.startswith(("http://", "https://")):
            out.append({"claim": str(f.get("claim") or ""), "url": url})
    return out


def _script_md(topic: str, hook: str, spoken: list[str], long_id: str) -> str:
    body = "\n".join(f"- {line}" for line in spoken)
    return f"# {topic}\n\nCut from the long video {long_id}. Hook on screen: {hook}\n\n{body}\n"


def _save(folder: Path, shorts_root: Path, src: LongSource, chosen: Pick, sents: list[Sentence], sha: str,
          start: float, end: float, now: datetime) -> None:
    spoken_sents = sents[chosen.first - 1:chosen.last]
    spoken = [s.text for s in spoken_sents]
    words = rebased(src.words, spoken_sents[0].first_word, spoken_sents[-1].last_word, start, end)
    hook, title = chosen.options["A"]["hook"], chosen.options["A"]["title"]  # option A until Dilshan picks
    script = {"topic": chosen.topic, "hook": hook, "point": spoken, "end_line": "", "shots": [], "speakers": ["Nova"],
              "facts": cut_facts(src, {s.chapter for s in spoken_sents}), "template": "T2", "shot_seconds": None,
              "options": chosen.options, "title": title, "channel": "nova", "kind": "cut", "hook_on_screen": True,
              "cut_from": {"id": src.id, "start": start, "end": end, "video_sha256": sha}}
    _write_atomic(folder / "script.json", json.dumps(script, indent=2, ensure_ascii=False))
    _write_atomic(folder / SCRIPT, _script_md(chosen.topic, hook, spoken, src.id))
    _write_atomic(folder / "credits.json", "[]")
    meta = {"topic": chosen.topic, "created": now.isoformat(timespec="seconds"), "words": len(words), "version": 1,
            "idea_id": None}
    _write_atomic(folder / "meta.json", json.dumps(meta, indent=2))
    write_words(folder / WORDS_JSON, to_json(folder.name, "long video", "long video", end - start, RATE, False, words))
    _write_atomic(shorts_root / "latest.json", json.dumps({"folder": folder.name}))


async def make_cut(src: LongSource, shorts_root: Path, brain: Brain, runner: Runner = run_ffmpeg,
                   clock: Clock = datetime.now, library: Path = styles.LIBRARY) -> CutResult:
    """Cut one Short from `src`. A video that already has its Short is skipped (`skipped`); a folder left without a
    `short.mp4` by a failed run is made again. Raises CutError (spoken), FfmpegError or OSError. The Short is a
    draft: nothing is uploaded or posted."""
    existing = await asyncio.to_thread(already_cut, shorts_root, src.id)
    if existing is not None and (existing.path / SHORT_MP4).is_file():
        return CutResult(existing, 0.0, "", skipped=True)
    sents = await asyncio.to_thread(sentences, src)
    banned = await asyncio.to_thread(lambda: styles.banned_handles(styles.load(library)))
    chosen = await pick(src, sents, brain, banned)
    start, end = cut_points(src.words, sents[chosen.first - 1].first_word, sents[chosen.last - 1].last_word)
    sha = await asyncio.to_thread(file_sha256, src.video)
    now = clock()
    if existing is not None:
        folder = existing.path
    else:
        await asyncio.to_thread(shorts_root.mkdir, parents=True, exist_ok=True)
        folder = await asyncio.to_thread(new_folder, shorts_root, now.date(), chosen.topic)
    short = ShortFolder(folder)
    await asyncio.to_thread(short.visuals.mkdir, parents=True, exist_ok=True)
    for stale in (SHORT_MP4, REVIEW):  # a re-cut after a failed run starts as a draft
        (folder / stale).unlink(missing_ok=True)
    # Saved before ffmpeg runs, so a failed run leaves a folder the next run finds (`already_cut`) and redoes.
    await asyncio.to_thread(_save, folder, shorts_root, src, chosen, sents, sha, start, end,
                            now if now.tzinfo else now.astimezone(timezone.utc))
    clip, tmp = short.visuals / CLIP, short.visuals / ".cut.tmp.mp4"
    try:
        await runner(reframe_command(src.video, start, end, tmp), CUT_TIMEOUT)
        await asyncio.to_thread(os.replace, tmp, clip)
    finally:
        tmp.unlink(missing_ok=True)
    wav, wav_tmp = folder / VOICE_WAV, folder / ".voice.tmp.wav"
    try:
        await runner(audio_command(src.video, start, end, wav_tmp), CUT_TIMEOUT)
        await asyncio.to_thread(os.replace, wav_tmp, wav)
    finally:
        wav_tmp.unlink(missing_ok=True)
    edit = await make_short(short, runner)
    return CutResult(short, edit.seconds, chosen.topic, edit)
