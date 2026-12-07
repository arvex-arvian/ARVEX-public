"""Meeting notes: decode the audio chunks into transcript lines, all on this PC, moved out of `transcribe.py` (#1740).

Nothing here logs speech: only counts and durations. Nothing here touches the network or the disk.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable

from ..stt import Transcriber
from .transcript_lines import Chunk, TranscriptLine, _gap, clock_text

log = logging.getLogger("arvex.notes.transcribe")  # the same logger name as before the split

DECODE_TIMEOUT_SECONDS = 120.0  # one 30 s chunk should take about 9 s; longer means the decoder is stuck
MAX_BACKLOG_SECONDS = 600.0  # queued audio above this drops the oldest chunk (about 38 MB of float32)


class TranscriptWorker:
    """Decodes chunks one at a time, in order, and hands out a line for each.

    `submit()` never blocks. `lag_s` is the audio queued plus the chunk being decoded. Past
    `max_backlog_s` the oldest chunk is dropped and a gap line stands in its place, so memory stays
    bounded and the hole is visible.
    """

    def __init__(self, transcriber: Transcriber, on_line: Callable[[TranscriptLine], None],
                 on_heard: Callable[[], None], max_backlog_s: float = MAX_BACKLOG_SECONDS,
                 decode_timeout_s: float = DECODE_TIMEOUT_SECONDS) -> None:
        self._transcriber = transcriber
        self._on_line = on_line
        self._on_heard = on_heard
        self._max_backlog_s = max_backlog_s
        self._decode_timeout_s = decode_timeout_s
        self._queue: list[Chunk | TranscriptLine] = []  # a TranscriptLine here is a gap waiting its turn
        self._current: Chunk | None = None
        self._wake = asyncio.Event()
        self._closing = False
        self._finished = asyncio.Event()
        self._task: asyncio.Task | None = None
        self.lines: list[TranscriptLine] = []

    @property
    def lag_s(self) -> float:
        queued = sum(item.seconds for item in self._queue if isinstance(item, Chunk))
        return queued + (self._current.seconds if self._current is not None else 0.0)

    def submit(self, chunk: Chunk) -> None:
        if self._closing:
            return
        self._queue.append(chunk)
        while sum(c.seconds for c in self._queue if isinstance(c, Chunk)) > self._max_backlog_s:
            self._drop_oldest()
        self._wake.set()

    async def run(self) -> None:
        self._task = asyncio.current_task()
        try:
            while True:
                if not self._queue:
                    if self._closing:
                        return
                    self._wake.clear()
                    await self._wake.wait()
                    continue
                item = self._queue.pop(0)
                if isinstance(item, TranscriptLine):
                    self._emit(item)
                    continue
                self._current = item
                await self._decode(item)  # if cancelled, `_current` stays so finish() can mark it a gap
                self._current = None
        finally:
            self._finished.set()

    async def finish(self, timeout_s: float) -> None:
        """Decode what is queued and end. After `timeout_s` what is left becomes gap lines."""
        self._closing = True
        self._wake.set()
        if self._task is None or self._task.done():
            self._flush_as_gaps()
            return
        try:
            await asyncio.wait_for(self._finished.wait(), timeout_s)
        except asyncio.TimeoutError:
            log.warning("Meeting notes: the transcript wasn't finished in time; %.0f s of audio was left",
                        self.lag_s)
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
            self._flush_as_gaps()

    # --- internals ---------------------------------------------------

    def _drop_oldest(self) -> None:
        index = next(i for i, item in enumerate(self._queue) if isinstance(item, Chunk))
        chunk = self._queue[index]
        gap = _gap(chunk.start_s, chunk.start_s + chunk.seconds)
        before = self._queue[index - 1] if index else None
        if isinstance(before, TranscriptLine):  # a gap right before: one wider gap
            self._queue[index - 1:index + 1] = [_gap(before.start_s, gap.end_s)]
        else:
            self._queue[index] = gap
        log.warning("Meeting notes fell behind: dropped %.0f s of audio from the queue", chunk.seconds)

    def _flush_as_gaps(self) -> None:
        pending = ([self._current] if self._current is not None else []) + self._queue
        self._current, self._queue = None, []
        for item in pending:
            self._emit(item if isinstance(item, TranscriptLine) else _gap(item.start_s, item.start_s + item.seconds))

    async def _decode(self, chunk: Chunk) -> None:
        try:
            text = await asyncio.wait_for(self._transcriber.transcribe(chunk.audio), self._decode_timeout_s)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # one bad chunk must not end the meeting; the error text could hold speech
            log.warning("Meeting notes: a %.0f s chunk couldn't be transcribed (%s)", chunk.seconds,
                        type(exc).__name__)
            self._emit(_gap(chunk.start_s, chunk.start_s + chunk.seconds))
            return
        text = (text or "").strip()
        if not text:
            return
        self._emit(TranscriptLine(chunk.start_s, chunk.start_s + chunk.seconds, text))
        try:
            self._on_heard()
        except Exception:
            log.exception("Meeting notes: the quiet clock reset failed")

    def _emit(self, line: TranscriptLine) -> None:
        self.lines.append(line)
        try:
            self._on_line(line)
        except Exception:
            log.exception("Meeting notes: a transcript line couldn't be passed on")
        log.debug("Meeting notes: line at %s (%d characters)", clock_text(line.start_s), len(line.text))
