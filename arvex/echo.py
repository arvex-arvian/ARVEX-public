"""Echo cancelling: take what the PC is playing out of the mic, so ARVEX can hear the user over its own voice (#526).

The laptop mic hears the speakers. The PC's own sound (WASAPI loopback, the same capture meeting notes
use) is the reference: a partitioned frequency-domain NLMS filter learns how the room turns it into
echo in the mic and subtracts that. A cross-correlation finds the bulk delay between the two streams
(speaker and driver latency), so the filter only has to cover the room's tail.

Both streams are timed by counting samples from an anchor, not by when their blocks arrive, so the
jitter of the audio threads doesn't move the alignment. Plain numpy; the PC's sound is recorded with
PyAudioWPatch in a process of its own (`capture_pc_sound`).

Split into small modules (#1730): the tuning and `ReferenceBuffer` in `echo_buffer.py`, the filter and delay
search in `echo_canceller.py`, the recorder process in `echo_capture.py`. Every name that moved is imported back
here, so `from arvex.echo import X` keeps working.
"""

from __future__ import annotations

import logging
import multiprocessing
import queue
import threading

from .audio import FRAME_SAMPLES, SAMPLE_RATE  # noqa: F401
from .echo_buffer import (  # noqa: F401
    ANCHOR_SLIP_SECONDS,
    DELAY_EDGE_SECONDS,
    DELAY_EVERY_SECONDS,
    DELAY_MARGIN_SECONDS,
    DELAY_MAX_SECONDS,
    DELAY_MIN_CONFIDENCE,
    DELAY_SAME_SECONDS,
    DELAY_SWITCH_CONFIDENCE,
    DELAY_WEAK_REPEATS,
    DOUBLE_TALK_RATIO,
    HISTORY_SECONDS,
    PARTITIONS,
    REFERENCE_SILENCE,
    STEP,
    N,
    ReferenceBuffer,
    SampleClock,
)
from .echo_canceller import EchoCanceller, find_delay  # noqa: F401
from .echo_capture import CHECK_SECONDS, _pick_loopback, capture_pc_sound  # noqa: F401

log = logging.getLogger(__name__)

READY_TIMEOUT_SECONDS = 10.0  # how long the capture process may take to open the PC's sound
RETRY_SECONDS = (5.0, 15.0, 60.0, 300.0, 900.0)  # #2130: waits before each new start; the last repeats


class PcSoundReference:
    """Feeds what the PC plays into a ReferenceBuffer, recorded by a separate process (#676).

    A reader thread here moves the blocks into the buffer. If the process dies or reports an error, `on_lost` is
    called (on the reader thread) and ARVEX carries on without echo cancelling. Then (#2130) the recorder is started
    again after RETRY_SECONDS (each wait longer, the last repeated): once it answers, a fresh buffer goes to `on_back`
    and echo cancelling is on again. One warning per outage and one line when it is back. A recorder that fails to
    start the first time makes `start()` raise instead.
    """

    def __init__(self, buffer: ReferenceBuffer, device: str | None = None, on_lost=None,
                 target=capture_pc_sound, on_back=None, retry_seconds: tuple[float, ...] = RETRY_SECONDS) -> None:
        self.buffer = buffer
        self.device = device
        self.on_lost = on_lost
        self.on_back = on_back  # gets the new ReferenceBuffer when the recorder is back (#2130)
        self.retry_seconds = retry_seconds
        self._target = target  # tests swap in a fake recorder
        self._process = None
        self._queue = None
        self._stop_process = None
        self._thread: threading.Thread | None = None
        self._stopping = threading.Event()

    def start(self) -> None:
        self._stopping.clear()
        name = self._open()
        self._thread = threading.Thread(target=self._run, name="echo-reference", daemon=True)
        self._thread.start()
        log.info("Echo cancelling on (PC sound from %s)", name)

    def _open(self) -> str:
        """Start the recorder process; the name of the device it records, or RuntimeError."""
        context = multiprocessing.get_context("spawn")
        self._queue = context.Queue(maxsize=400)
        self._stop_process = context.Event()
        self._process = context.Process(target=self._target, args=(self.device, self._queue, self._stop_process),
                                        name="arvex-pc-sound", daemon=True)
        self._process.start()
        try:
            first = self._queue.get(timeout=READY_TIMEOUT_SECONDS)
        except queue.Empty:
            first = ("error", "no answer from the PC sound recorder")
        if first[0] != "ready":
            self._close_process()
            raise RuntimeError(first[1] if len(first) > 1 else "the PC sound recorder failed")
        return first[1]

    def _run(self) -> None:  # runs on the reader thread
        while not self._stopping.is_set():
            reason = self._read()
            if self._stopping.is_set():
                return
            self._close_process()
            log.warning("Lost the PC's sound (%s), so echo cancelling is off; trying again in %.0f s.",
                        reason, self.retry_seconds[0])
            if self.on_lost is not None:
                self.on_lost()
            if not self._reopen():
                return

    def _read(self) -> str:
        """Move blocks into the buffer until the recorder is lost; why it was lost ("" when stopping)."""
        while not self._stopping.is_set():
            try:
                item = self._queue.get(timeout=0.5)
            except queue.Empty:
                if self._process is not None and not self._process.is_alive():
                    return f"the recorder stopped (exit code {self._process.exitcode})"
                continue
            except (EOFError, OSError) as exc:
                return str(exc)
            if item[0] == "sound":
                try:
                    self.buffer.add(item[2], now=item[1])
                except Exception as exc:
                    return f"{type(exc).__name__}: {exc}"
            elif item[0] == "error":
                return item[1]
        return ""

    def _reopen(self) -> bool:
        """Start the recorder again with a back-off until it answers; False when ARVEX is stopping."""
        tries = 0
        while True:
            wait = self.retry_seconds[min(tries, len(self.retry_seconds) - 1)]
            if self._stopping.wait(wait):
                return False
            tries += 1
            try:
                name = self._open()
            except Exception as exc:  # still gone: quiet until it is back, the warning above covers the outage
                log.debug("The PC sound recorder is still off (%s), try %d", exc, tries)
                continue
            self.buffer = ReferenceBuffer()  # a new recorder starts a new timeline
            log.info("The PC's sound is back (%s, after %d tries), so echo cancelling is on again.", name, tries)
            if self.on_back is not None:
                self.on_back(self.buffer)
            return True

    def _close_process(self) -> None:
        process, self._process = self._process, None
        if self._stop_process is not None:
            self._stop_process.set()
        if process is not None:
            process.join(timeout=2.0)
            if process.is_alive():
                process.terminate()
                process.join(timeout=2.0)

    def stop(self) -> None:
        self._stopping.set()  # also ends a wait between restarts at once
        if self._stop_process is not None:
            self._stop_process.set()
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout=2.0)
        self._close_process()
