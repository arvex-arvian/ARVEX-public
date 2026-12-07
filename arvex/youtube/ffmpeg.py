"""Run ffmpeg (the copy that ships with imageio-ffmpeg) with a timeout. Tests pass a fake `Runner` instead."""

from __future__ import annotations

import asyncio
import contextlib
import os
from collections.abc import Awaitable, Callable

from ..voices import ffmpeg_path

WIDTH, HEIGHT, FPS = 1080, 1920, 30
# Every clip ends up 1080x1920, 30 fps, H.264, no audio track.
FIT = (f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease,"
       f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2,fps={FPS},format=yuv420p")
# Stock is always portrait already: fill the frame and trim the few pixels left over, with no black bars.
FILL = (f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,"
        f"crop={WIDTH}:{HEIGHT},fps={FPS},format=yuv420p")
ENCODE = ["-an", "-c:v", "libx264", "-preset", "veryfast", "-movflags", "+faststart"]

Runner = Callable[[list[str], float], Awaitable[None]]


class FfmpegError(RuntimeError):
    pass


BELOW_NORMAL_PRIORITY_CLASS = 0x00004000  # Windows process flag: a long render must not slow a game or a call


async def run_ffmpeg(args: list[str], timeout: float, low_priority: bool = False) -> None:
    """ffmpeg with `args`. Raises FfmpegError when it is missing, fails or takes longer than `timeout`.
    `low_priority` starts it below normal priority on Windows (no effect elsewhere)."""
    exe = ffmpeg_path()
    if exe is None:
        raise FfmpegError("ffmpeg isn't installed (pip install imageio-ffmpeg)")
    try:
        proc = await asyncio.create_subprocess_exec(
            exe, "-hide_banner", "-loglevel", "error", "-y", *args,
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            **({"creationflags": BELOW_NORMAL_PRIORITY_CLASS} if low_priority and os.name == "nt" else {}))
    except OSError as exc:
        raise FfmpegError("ffmpeg wouldn't start") from exc
    try:
        code = await asyncio.wait_for(proc.wait(), timeout)
    except asyncio.TimeoutError as exc:
        raise FfmpegError("ffmpeg took too long") from exc
    finally:
        if proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            await proc.wait()
    if code != 0:
        raise FfmpegError(f"ffmpeg failed (exit code {code})")
