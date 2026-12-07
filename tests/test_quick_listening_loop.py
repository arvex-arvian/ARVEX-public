"""Quick listening (#1980) in the running listen loop: the final transcript waits behind at most one partial, a stable
end is timed like a pause end, and partial text never reaches the log."""

import asyncio
import logging
import threading
import time

import numpy as np

import arvex.assistant as module
from arvex.stt import Transcript

from .fakes import FakeMic, FakeTranscriber
from .quick_listening_fakes import make_assistant, noise_frame, quiet_frame, speech_frame
from .test_assistant import running, wait_for  # noqa: F401  (running is a fixture)

SECRET_WORDS = "zebra quartz violet"  # only ever in a partial: it must never show up in the log


class PacedMic(FakeMic):
    """Lets other tasks (the partials) run between frames, as a real mic does."""

    async def read(self):
        for _ in range(5):
            await asyncio.sleep(0)
        return await super().read()

    def frames(self, make, seconds):
        for k in range(round(seconds / 0.03)):
            self.queue.put_nowait(make(k))


class SteadyPartials(FakeTranscriber):
    def __init__(self, assistant_ref):
        super().__init__(["Open my mail."])
        self.ref = assistant_ref
        self.heard_at_seen = []

    async def transcribe_partial(self, audio):
        self.heard_at_seen.append(self.ref[0]._heard_at)
        return Transcript(SECRET_WORDS, 0.9)


async def test_a_stable_end_is_timed_and_logged_like_a_pause_end_without_its_words(running, monkeypatch, caplog):  # noqa: F811,E501
    monkeypatch.setattr(module, "UNMUTE_GUARD_SECONDS", 0.0)
    caplog.set_level(logging.DEBUG, logger="arvex")
    ref = []
    transcriber = SteadyPartials(ref)
    mic = PacedMic()
    assistant = running(make_assistant(transcriber, mic=mic, listen_timeout=2.0))
    ref.append(assistant)
    await wait_for(lambda: assistant.hub.states() == ["idle"])
    hearing = asyncio.create_task(assistant._hear(2.0, trigger="hotkey"))
    await wait_for(lambda: assistant._listen_future is not None)
    mic.frames(speech_frame, 1.0)
    mic.frames(lambda k: noise_frame(), 10.0)  # a fan: only the stable words can end this before the cap
    heard = await asyncio.wait_for(hearing, 10.0)

    assert heard.text == "Open my mail." and heard.reason == "turn"
    assert assistant._listen_segmenter.last_end == "stable"
    assert transcriber.heard_at_seen and all(at is None for at in transcriber.heard_at_seen)  # never set by a partial
    assert assistant._heard_at is not None  # set by _hear itself, the same line as a pause end (#2004)
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("Listen turn ended: ")]
    assert len(lines) == 1 and lines[0].startswith("Listen turn ended: stable after ")
    assert f"; {len(transcriber.heard_at_seen)} partials, " in lines[0]
    assert all(word not in caplog.text.lower() for word in SECRET_WORDS.split())


class LockedPartials(FakeTranscriber):
    """Partials and the final transcript share one lock, like Whisper's decode lock; each partial holds it 0.25 s."""

    PARTIAL_SECONDS = 0.25

    def __init__(self, assistant_ref):
        super().__init__([])
        self.ref = assistant_ref
        self.lock = threading.Lock()
        self.started_after_end = 0
        self.partials = 0
        self.final_waits = []

    def _partial(self):
        with self.lock:
            time.sleep(self.PARTIAL_SECONDS)
        self.partials += 1
        return Transcript(f"still talking {self.partials}", 0.9)  # never stable: the pause ends this turn

    async def transcribe_partial(self, audio):
        future = self.ref[0]._listen_future
        if future is None or future.done():
            self.started_after_end += 1
        return await asyncio.to_thread(self._partial)

    def _final(self):
        asked = time.monotonic()
        with self.lock:
            self.final_waits.append(time.monotonic() - asked)
        return "Open my mail."

    async def transcribe(self, audio, hint=""):
        return await asyncio.to_thread(self._final)


async def test_the_final_transcript_waits_behind_at_most_one_partial(running, monkeypatch):  # noqa: F811
    monkeypatch.setattr(module, "UNMUTE_GUARD_SECONDS", 0.0)
    ref = []
    transcriber = LockedPartials(ref)
    mic = PacedMic()
    assistant = running(make_assistant(transcriber, mic=mic, listen_timeout=2.0))
    ref.append(assistant)
    await wait_for(lambda: assistant.hub.states() == ["idle"])
    for _ in range(3):
        hearing = asyncio.create_task(assistant._hear(2.0, trigger="hotkey"))
        await wait_for(lambda: assistant._listen_future is not None)
        mic.frames(speech_frame, 2.0)
        mic.frames(lambda k: quiet_frame(), 1.0)
        heard = await asyncio.wait_for(hearing, 10.0)
        assert heard.text == "Open my mail."
        assert assistant._listen_segmenter.last_end == "pause"
        task = assistant._partial_task
        if task is not None:
            await asyncio.wait({task}, timeout=2.0)
    assert transcriber.partials >= 3 and transcriber.started_after_end == 0
    assert len(transcriber.final_waits) == 3 and max(transcriber.final_waits) <= 0.3


async def test_a_transcriber_without_partials_listens_as_before(running, monkeypatch, caplog):  # noqa: F811
    monkeypatch.setattr(module, "UNMUTE_GUARD_SECONDS", 0.0)
    caplog.set_level(logging.INFO, logger="arvex")
    mic = PacedMic()
    assistant = running(make_assistant(FakeTranscriber(["Open my mail."]), mic=mic, listen_timeout=2.0))
    await wait_for(lambda: assistant.hub.states() == ["idle"])
    hearing = asyncio.create_task(assistant._hear(2.0, trigger="hotkey"))
    await wait_for(lambda: assistant._listen_future is not None)
    mic.frames(speech_frame, 1.0)
    mic.frames(lambda k: quiet_frame(), 1.0)
    heard = await asyncio.wait_for(hearing, 10.0)
    assert heard.text == "Open my mail." and assistant._partial_task is None
    assert "Listen turn ended: pause after " in caplog.text and "; 0 partials, 0 ms total, max 0 ms" in caplog.text
    assert isinstance(heard.audio, np.ndarray)


async def test_a_failure_starting_a_partial_never_reaches_the_mic_and_stops_partials(running, monkeypatch, caplog):  # noqa: F811,E501
    assistant = running(make_assistant(FakeTranscriber(["x"]), mic=PacedMic(), listen_timeout=2.0))
    assistant._begin_quick_turn()

    def boom():
        raise RuntimeError("segmenter state")

    monkeypatch.setattr(assistant, "_start_partial", boom)
    assistant._maybe_partial()  # must not raise: the mic router would call it a dead mic
    assert assistant._quick.stopped
    assert "couldn't start a partial" in caplog.text


async def test_ending_the_turn_cancels_a_partial_still_running(running):  # noqa: F811
    assistant = running(make_assistant(FakeTranscriber(["x"]), mic=PacedMic(), listen_timeout=2.0))
    assistant._begin_quick_turn()
    task = assistant._partial_task = asyncio.create_task(asyncio.sleep(30))
    assistant._end_quick_turn(None)
    await asyncio.sleep(0)
    assert task.cancelled()
