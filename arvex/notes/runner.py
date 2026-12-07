"""Ties one meeting's capture, chunking and transcript worker together (see docs/design/meeting-notes.md)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable

from ..stt import Transcriber
from .capture import AudioKeeper, DualCapture
from .session import NotesSession
from .transcribe import TranscriptLine, TranscriptWorker, timed_chunks

log = logging.getLogger(__name__)

DRAIN_SECONDS = 30.0  # after stop, the queue gets this long to finish; what is left becomes gap lines
FLUSH_SECONDS = 5.0  # after the streams close, the audio already mixed gets this long to be chunked


class NotesRunner:
    def __init__(self, capture: DualCapture, transcriber: Transcriber, session: NotesSession,
                 keeper: AudioKeeper | None = None, on_crash: Callable[[], None] = lambda: None,
                 on_line: Callable[[TranscriptLine], None] = lambda _line: None) -> None:
        self.capture = capture
        self._keeper = keeper
        self._on_crash = on_crash
        self._session = session
        self._worker = TranscriptWorker(transcriber, on_line, session.heard)
        self._tasks: list[asyncio.Task] = []
        self._pump_task: asyncio.Task | None = None
        self._stopped = False

    @property
    def lines(self) -> list[TranscriptLine]:
        return self._worker.lines

    @property
    def lag_s(self) -> float:
        return self._worker.lag_s

    async def start(self) -> None:
        """Open the capture (CaptureUnavailable passes through, with nothing left open) and start working."""
        self.capture.start()
        loop = asyncio.get_running_loop()
        self._pump_task = loop.create_task(self._pump(), name="arvex-notes-chunks")
        self._tasks = [self._pump_task, loop.create_task(self._worker.run(), name="arvex-notes-worker")]
        for task in self._tasks:
            task.add_done_callback(self._task_done)

    async def stop_capture(self) -> None:
        """Close the streams now, so nothing more is heard. Safe to call twice."""
        self.capture.stop()

    def abort(self) -> None:
        """Shutdown: close the streams and end the tasks without waiting for the transcript."""
        self._stopped = True
        self.capture.stop()
        for task in self._tasks:
            task.cancel()

    async def stop(self) -> list[TranscriptLine]:
        """Close the streams if still open, chunk what was heard, finish the transcript and return it."""
        if self._stopped:
            return self.lines
        self._stopped = True
        self.capture.stop()
        try:
            if self._pump_task is not None:
                with contextlib.suppress(Exception):  # a crash was already reported by the done callback
                    await asyncio.wait_for(asyncio.shield(self._pump_task), FLUSH_SECONDS)
            await self._worker.finish(DRAIN_SECONDS)
        finally:
            for task in self._tasks:
                task.cancel()
            await asyncio.gather(*self._tasks, return_exceptions=True)
        log.info("Meeting notes stopped: %d transcript lines", len(self.lines))
        return self.lines

    async def _pump(self) -> None:
        async for chunk in timed_chunks(self.capture, lambda: self._session.paused, self._keeper):
            self._worker.submit(chunk)

    def _task_done(self, task: asyncio.Task) -> None:
        if task.cancelled() or task.exception() is None:
            return
        log.error("Meeting notes task %s stopped (%s)", task.get_name(), type(task.exception()).__name__)
        if self._stopped:
            return
        with contextlib.suppress(Exception):
            self.capture.stop()  # the recording sign must not stay on
        self._on_crash()
