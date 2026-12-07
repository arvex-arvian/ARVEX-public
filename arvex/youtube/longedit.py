"""Put a long video together (#1114): the scenes, Nova in the corner and the voice become `long.mp4`, then
`captions.srt` and `description.txt` are written from the same timeline.

Scene cuts, description chapters and captions all come from `timeline.json` (and `words.json`), so the chapter times
in the description are within a second of the real cuts by construction: each is the chapter's start floored to a
whole second, the first at `0:00`. A chapter is at least 10 seconds long, so after flooring it is still 10 or more.
The video is encoded for a phone: CRF 23 with a 2.5 Mbit/s ceiling and AAC at 128k, about 160 MB for 8 minutes,
under the 300 MB cap. The result is checked (length 5:00 to 8:00, size) before it counts.

The description and caption text live in `longtext.py` (#1769) and are re-exported here.
"""

from __future__ import annotations

import asyncio
import os
import struct
from pathlib import Path

from .ffmpeg import FfmpegError, Runner, run_ffmpeg
from .host import HOST_DIR, HOST_LIST, overlay_position
from .longtext import (  # noqa: F401  (moved in #1769; re-exported so old imports keep working)
    AI_LINE,
    CAPTION_CHARS,
    CAPTION_GAP,
    CAPTION_SECONDS,
    DESCRIPTION_MAX,
    MIN_CAPTION,
    SOURCES_LISTED,
    _srt_time,
    chapter_lines,
    chapter_problems,
    make_description,
    make_srt,
    stamp,
)
from .longvoice import (  # noqa: F401  (Timeline is only re-exported since #1769)
    MAX_SECONDS,
    MIN_CHAPTER_WORDS,
    MIN_SECONDS,
    TIMELINE,
    VOICE_WAV,
    LongVideoError,
    LongVideoRejected,
    Timeline,
    length_hint,
    read_timeline,
)
from .review import LONG_VIDEO
from .words import WORDS_JSON, read_words

CAPTIONS = "captions.srt"
DESCRIPTION = "description.txt"
SCENES_LIST = "scenes.txt"
LONG_VIDEO_MAX = 300 * 1024 * 1024  # bigger is refused, never truncated (the phone holds the video in memory)
ASSEMBLE_TIMEOUT = 3600.0


def scene_name(n: int) -> str:
    return f"scene-{n:02d}.mp4"


def mp4_seconds(path: Path) -> float | None:
    """The length of an MP4 from its `mvhd` box, or None when it can't be read. No ffprobe needed."""
    try:
        with open(path, "rb") as f:
            size = path.stat().st_size
            pos = 0
            while pos + 8 <= size:
                f.seek(pos)
                head = f.read(16)
                length, kind = struct.unpack(">I4s", head[:8])
                header = 8
                if length == 1:
                    length, header = struct.unpack(">Q", head[8:16])[0], 16
                elif length == 0:
                    length = size - pos
                if length < header:
                    return None
                if kind == b"moov":
                    f.seek(pos + header)
                    return _mvhd_seconds(f.read(min(length - header, 1 << 20)))
                pos += length
    except (OSError, struct.error):
        return None
    return None


def _mvhd_seconds(moov: bytes) -> float | None:
    pos = 0
    while pos + 8 <= len(moov):
        length, kind = struct.unpack(">I4s", moov[pos:pos + 8])
        if length < 8:
            return None
        if kind == b"mvhd":
            body = moov[pos + 8:pos + length]
            if body[:1] == b"\x01":
                scale, duration = struct.unpack(">IQ", body[20:32])
            else:
                scale, duration = struct.unpack(">II", body[12:20])
            return duration / scale if scale else None
        pos += length
    return None


def _threads() -> str:
    return str(max(1, (os.cpu_count() or 2) // 2))


async def assemble(folder: Path, script: dict, runner: Runner = run_ffmpeg) -> Path:
    """Make `long.mp4`, `captions.srt` and `description.txt` in `folder` from the scenes, the host overlay and the
    voice. Raises LongVideoError, with a line that is safe to speak, when a part is missing, ffmpeg fails, the
    video is outside 5:00 to 8:00 or over the size cap, or a chapter breaks YouTube's rules. The old files stay
    until the new video has passed these checks."""
    try:
        timeline = await asyncio.to_thread(read_timeline, folder / TIMELINE)
        words = await asyncio.to_thread(read_words, folder / WORDS_JSON)
    except (OSError, ValueError):
        raise LongVideoError("the voice timings are missing") from None
    names = [scene_name(c.n) for c in timeline.chapters]
    missing = [n for n in names if not (folder / n).is_file()]
    if missing or not (folder / VOICE_WAV).is_file() or not (folder / HOST_DIR / HOST_LIST).is_file():
        raise LongVideoError("a scene, the voice or the host picture is missing")
    description = make_description(script, timeline)
    if problems := chapter_problems(description):
        raise LongVideoRejected(f"The chapters break YouTube's rules: {problems[0]}.",
                                f"In the last script a chapter took under 10 seconds to speak: give every chapter at "
                                f"least {MIN_CHAPTER_WORDS} spoken words.")
    (folder / SCENES_LIST).write_text("".join(f"file '{n}'\n" for n in names), encoding="utf-8")
    x, y = overlay_position()
    tmp = folder / ".long.tmp.mp4"
    args = ["-f", "concat", "-safe", "0", "-i", str(folder / SCENES_LIST),
            "-f", "concat", "-safe", "0", "-i", str(folder / HOST_DIR / HOST_LIST),
            "-i", str(folder / VOICE_WAV),
            "-filter_complex", f"[0:v][1:v]overlay={x}:{y}:shortest=1,format=yuv420p[v]",
            "-map", "[v]", "-map", "2:a", "-r", "30", "-t", f"{timeline.seconds:.3f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-maxrate", "2.5M", "-bufsize", "5M",
            "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", "-threads", _threads(), str(tmp)]
    try:
        await runner(args, ASSEMBLE_TIMEOUT)
        if not tmp.is_file():
            raise FfmpegError("ffmpeg made no file")
    except FfmpegError as exc:
        raise LongVideoError(f"putting the video together failed: {exc}") from None
    length = mp4_seconds(tmp)
    if length is None:
        raise LongVideoError("I couldn't read the length of the finished video")
    if not MIN_SECONDS <= length <= MAX_SECONDS + 1:
        raise LongVideoRejected(f"The finished video is {int(length) // 60}:{int(length) % 60:02d}, outside the "
                                "5:00 to 8:00 a long video must be.", length_hint(length))
    if tmp.stat().st_size > LONG_VIDEO_MAX:
        raise LongVideoRejected("The finished video is over 300 MB, too big for the phone.",
                                "The last video came out over 300 MB: write this one shorter, with fewer spoken "
                                "words in every chapter.")
    srt = make_srt(words)
    await asyncio.to_thread((folder / CAPTIONS).write_text, srt, "utf-8")
    await asyncio.to_thread((folder / DESCRIPTION).write_text, description, "utf-8")
    os.replace(tmp, folder / LONG_VIDEO)
    return folder / LONG_VIDEO
