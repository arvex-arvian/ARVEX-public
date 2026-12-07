"""Screen recording with ffmpeg `gdigrab`: video only, never any audio, and never longer than the cap.

The region is in physical pixels (from `arvex/monitors.py`), because Windows scaling makes logical coordinates wrong.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from ..voices import ffmpeg_path
from .ffmpeg import ENCODE, FIT, FPS

log = logging.getLogger(__name__)

MAX_SECONDS = 60
FINISH_GRACE = 10.0  # after the cap or a stop, how long ffmpeg gets to close the file before it is killed


class RecordError(Exception):
    """The recording failed or produced nothing."""


@dataclass(frozen=True)
class Region:
    x: int
    y: int
    width: int
    height: int


class ScreenRecorder(Protocol):
    async def record(self, out: Path, region: Region, stop: asyncio.Event, max_seconds: float = MAX_SECONDS) -> None:
        """Record `region` to `out` until `max_seconds` or `stop` is set. Raises RecordError."""
        ...


class GdigrabRecorder:
    def command(self, exe: str, out: Path, region: Region, max_seconds: float) -> list[str]:
        seconds = min(float(max_seconds), float(MAX_SECONDS))
        return [exe, "-hide_banner", "-loglevel", "error", "-y",
                "-f", "gdigrab", "-framerate", str(FPS), "-draw_mouse", "0",
                "-offset_x", str(region.x), "-offset_y", str(region.y),
                "-video_size", f"{region.width}x{region.height}", "-t", f"{seconds:g}", "-i", "desktop",
                "-vf", FIT, *ENCODE, str(out)]  # ENCODE has -an: no audio, and no dshow input at all

    async def record(self, out: Path, region: Region, stop: asyncio.Event, max_seconds: float = MAX_SECONDS) -> None:
        exe = ffmpeg_path()
        if exe is None:
            raise RecordError("ffmpeg isn't installed")
        out.parent.mkdir(parents=True, exist_ok=True)
        cmd = self.command(exe, out, region, max_seconds)
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL)
        except OSError as exc:
            raise RecordError("ffmpeg wouldn't start") from exc
        waiter = asyncio.ensure_future(stop.wait())
        done = asyncio.ensure_future(proc.wait())
        try:
            await asyncio.wait({waiter, done}, timeout=min(max_seconds, MAX_SECONDS) + FINISH_GRACE,
                               return_when=asyncio.FIRST_COMPLETED)
            if proc.returncode is None and stop.is_set() and proc.stdin is not None:
                with contextlib.suppress(OSError, RuntimeError):
                    proc.stdin.write(b"q")  # ffmpeg's graceful stop: it closes the file properly
                    await proc.stdin.drain()
                await asyncio.wait({done}, timeout=FINISH_GRACE)
        finally:  # also runs on cancel (kill switch, shutdown): never leave ffmpeg running
            waiter.cancel()
            done.cancel()
            if proc.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    proc.kill()
                await proc.wait()
        if not out.is_file() or out.stat().st_size == 0:
            raise RecordError("the recording is empty")

