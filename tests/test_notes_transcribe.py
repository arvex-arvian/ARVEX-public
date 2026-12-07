"""Meeting-notes transcription: fake audio sources and a fake transcriber. No microphone, model or API key."""

import asyncio
import logging
import socket
import sys
import types

import numpy as np
import pytest

from arvex.audio import FRAME_SAMPLES, FRAME_SECONDS, SegmenterConfig, SpeechSegmenter
from arvex.config import Settings
from arvex.notes.capture import CaptureUnavailable, DualCapture, RouterMicSource, build_capture
from arvex.notes.runner import NotesRunner
from arvex.notes.session import NotesSession
from arvex.notes.transcribe import Chunk, TranscriptLine, TranscriptWorker, timed_chunks
from arvex.stt import WhisperTranscriber

from .test_notes_capture import FakeSource, speech_and_silence, tone

CANARY = "zebra-canary-phrase"


def loud(frames, seed=2):
    rng = np.random.default_rng(seed)
    return [(rng.standard_normal(FRAME_SAMPLES) * 0.2).astype(np.float32) for _ in range(frames)]


def quiet(frames, seed=3):
    rng = np.random.default_rng(seed)
    return [(rng.standard_normal(FRAME_SAMPLES) * 0.001).astype(np.float32) for _ in range(frames)]


class FrameFeed:
    """Stands in for DualCapture.mixed(): `index` is the frame being handed out, so a test can pause on it."""

    def __init__(self, frames):
        self.frames = frames
        self.index = -1

    async def mixed(self):
        for index, frame in enumerate(self.frames):
            self.index = index
            yield frame


async def chunks_from(frames, paused=lambda feed: False, config=None):
    feed = FrameFeed(frames)
    return [c async for c in timed_chunks(feed, lambda: paused(feed), config=config)]


async def settle(times=30):
    for _ in range(times):
        await asyncio.sleep(0)


# --- chunking -----------------------------------------------------------------
async def test_chunk_times_count_audio_frames_not_the_clock():
    chunks = await chunks_from(speech_and_silence())
    assert len(chunks) == 1
    speech_start = 50 * FRAME_SECONDS  # the loud part begins at frame 50
    assert speech_start - 0.5 <= chunks[0].start_s <= speech_start
    assert chunks[0].audio.dtype == np.float32


async def test_a_long_talk_is_cut_at_30_seconds():
    syllables = [f * (1.0 if k % 12 < 9 else 0.02) for k, f in enumerate(loud(1100))]  # speech dips, hiss doesn't
    chunks = await chunks_from(quiet(50) + syllables + quiet(100) + loud(40) + quiet(50))
    assert len(chunks) == 3  # the first 30 s, the rest of the talk, then the short one
    assert all(len(c.audio) <= 30.1 * 16000 for c in chunks)
    assert chunks[1].start_s == pytest.approx(chunks[0].start_s + len(chunks[0].audio) / 16000, abs=0.1)
    assert chunks[2].start_s > 1150 * FRAME_SECONDS  # counted from the first frame, not from the last cut


async def test_speech_still_going_when_capture_ends_is_flushed():
    chunks = await chunks_from(quiet(50) + loud(40))
    assert len(chunks) == 1 and len(chunks[0].audio) >= 40 * FRAME_SAMPLES


async def test_frames_while_paused_are_thrown_away_and_time_keeps_counting():
    frames = speech_and_silence() + speech_and_silence()
    first = len(frames) // 2
    chunks = await chunks_from(frames, paused=lambda feed: feed.index < first)
    assert len(chunks) == 1
    assert chunks[0].start_s > (first + 50) * FRAME_SECONDS - 0.5  # the second talk, at its place in time


async def test_half_a_sentence_before_a_pause_is_not_kept():
    frames = quiet(50) + loud(40) + quiet(50)
    assert await chunks_from(frames, paused=lambda feed: feed.index >= 70) == []


# --- the worker -----------------------------------------------------------------
def chunk(start, seconds):
    return Chunk(start, np.zeros(int(seconds * 16000), dtype=np.float32))


class Scripted:
    """A transcriber with texts per call, and optional gates to hold a call until the test lets it go."""

    def __init__(self, texts=(), gates=None, fail=(), delays=None):
        self.texts, self.gates, self.fail, self.delays = list(texts), gates or {}, set(fail), delays or {}
        self.calls = 0

    async def transcribe(self, audio, hint=""):
        n, self.calls = self.calls, self.calls + 1
        for _ in range(self.delays.get(n, 0)):
            await asyncio.sleep(0)
        if n in self.gates:
            await self.gates[n].wait()
        if n in self.fail:
            raise RuntimeError(f"model broke on {CANARY}")
        return self.texts[n] if n < len(self.texts) else f"line {n}"


def make_worker(transcriber, **kwargs):
    lines, heard = [], []
    worker = TranscriptWorker(transcriber, lines.append, lambda: heard.append(1), **kwargs)
    return worker, lines, heard


async def running(worker):
    task = asyncio.create_task(worker.run())
    await settle()  # the worker is waiting for chunks, as it is once a meeting has started
    return task


async def test_lines_come_out_in_order_even_when_decodes_take_different_times():
    worker, lines, _ = make_worker(Scripted(delays={0: 40, 1: 0, 2: 15}))
    task = await running(worker)
    for k in range(3):
        worker.submit(chunk(k * 10.0, 5))
    await worker.finish(5)
    await task
    assert [line.text for line in lines] == ["line 0", "line 1", "line 2"]
    assert [line.render() for line in lines][1] == "[00:00:10] line 1"
    assert worker.lines == lines


async def test_a_slow_decoder_makes_lag_rise_and_it_falls_when_caught_up():
    gate = asyncio.Event()
    worker, lines, _ = make_worker(Scripted(gates={0: gate}))
    task = await running(worker)
    worker.submit(chunk(0, 10))
    await settle()
    worker.submit(chunk(10, 10))
    assert worker.lag_s == pytest.approx(20)  # one being decoded, one queued
    gate.set()
    await worker.finish(5)
    await task
    assert worker.lag_s == 0 and len(lines) == 2


async def test_past_the_backlog_the_oldest_chunk_becomes_a_gap_line_in_its_place():
    gate = asyncio.Event()
    worker, lines, _ = make_worker(Scripted(gates={0: gate}), max_backlog_s=25)
    task = await running(worker)
    worker.submit(chunk(0, 10))
    await settle()
    for k in (1, 2, 3):
        worker.submit(chunk(k * 10.0, 10))
    assert worker.lag_s == pytest.approx(30)  # the dropped chunk's audio is gone from memory
    gate.set()
    await worker.finish(5)
    await task
    assert [line.render() for line in lines] == [
        "[00:00:00] line 0", "[gap 00:00:10–00:00:20, not transcribed]", "[00:00:20] line 1", "[00:00:30] line 2"]


async def test_neighbouring_dropped_chunks_make_one_gap_line():
    gate = asyncio.Event()
    worker, lines, _ = make_worker(Scripted(gates={0: gate}), max_backlog_s=15)
    task = await running(worker)
    worker.submit(chunk(0, 10))
    await settle()
    for k in (1, 2, 3, 4):
        worker.submit(chunk(k * 10.0, 10))
    gate.set()
    await worker.finish(5)
    await task
    gaps = [line for line in lines if line.gap]
    assert len(gaps) == 1 and (gaps[0].start_s, gaps[0].end_s) == (10, 40)


async def test_a_failed_decode_leaves_a_gap_and_the_worker_carries_on(caplog):
    caplog.set_level(logging.DEBUG)
    worker, lines, heard = make_worker(Scripted(fail={1}))
    task = await running(worker)
    for k in range(3):
        worker.submit(chunk(k * 10.0, 5))
    await worker.finish(5)
    await task
    assert [line.gap for line in lines] == [False, True, False]
    assert lines[1].render() == "[gap 00:00:10–00:00:15, not transcribed]"
    assert len(heard) == 2
    assert CANARY not in caplog.text  # the error's own text could hold speech


async def test_a_decode_that_hangs_times_out_into_a_gap():
    worker, lines, _ = make_worker(Scripted(gates={0: asyncio.Event()}), decode_timeout_s=0.05)
    task = await running(worker)
    worker.submit(chunk(0, 5))
    worker.submit(chunk(5, 5))
    await worker.finish(5)
    await task
    assert [line.gap for line in lines] == [True, False]


async def test_finish_gives_up_after_its_time_and_marks_what_is_left_as_gaps():
    worker, lines, _ = make_worker(Scripted(gates={0: asyncio.Event()}))
    task = await running(worker)
    worker.submit(chunk(0, 5))
    await settle()
    worker.submit(chunk(5, 5))
    await worker.finish(0.05)
    assert task.done()
    assert [line.render() for line in lines] == [
        "[gap 00:00:00–00:00:05, not transcribed]", "[gap 00:00:05–00:00:10, not transcribed]"]
    assert worker.lag_s == 0


async def test_only_chunks_with_text_count_as_heard():
    worker, lines, heard = make_worker(Scripted(texts=["hello", "  ", ""]))
    task = await running(worker)
    for k in range(3):
        worker.submit(chunk(k * 5.0, 2))
    await worker.finish(5)
    await task
    assert len(lines) == 1 and len(heard) == 1


# --- the runner -----------------------------------------------------------------
class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


def make_runner(frames, transcriber, on_crash=lambda: None, **source_kwargs):
    source = FakeSource(frames, **source_kwargs)
    capture = DualCapture("mic", source, None, lambda _: None)
    session = NotesSession("", 3600, Clock())
    return NotesRunner(capture, transcriber, session, on_crash=on_crash), source, session


async def wait_until_read(source):
    while source.script:
        await asyncio.sleep(0)
    await settle(60)


async def test_stop_closes_the_streams_then_transcribes_the_speech_in_progress():
    runner, source, session = make_runner(quiet(50) + loud(40) + quiet(50) + loud(40),
                                          Scripted(texts=["first part", "the last words"]))
    await runner.start()
    await wait_until_read(source)
    await runner.stop_capture()
    assert not source.open
    lines = await runner.stop()
    assert [line.text for line in lines] == ["first part", "the last words"]
    assert lines[0].start_s < lines[1].start_s
    await runner.stop_capture()  # twice is fine
    assert await runner.stop() is lines


async def test_nothing_starts_when_no_source_opens():
    runner, source, _ = make_runner([], Scripted(), fail_start=True)
    with pytest.raises(CaptureUnavailable):
        await runner.start()
    assert not source.open and runner._tasks == []


async def test_a_worker_that_crashes_closes_the_capture_and_tells_the_session_to_end():
    crashed = []
    runner, source, _ = make_runner(quiet(5), Scripted(), on_crash=lambda: crashed.append(1))

    async def boom():
        raise ValueError("worker bug")

    runner._worker.run = boom
    await runner.start()
    await settle()
    assert crashed == [1] and not source.open
    await runner.stop()  # still cleans up


async def test_paused_session_records_nothing():
    runner, source, session = make_runner(speech_and_silence(), Scripted())
    session.pause()
    await runner.start()
    await wait_until_read(source)
    assert await runner.stop() == []


async def test_a_meeting_writes_no_audio_opens_no_socket_and_logs_no_speech(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    monkeypatch.chdir(tmp_path)

    def no_network(*_args, **_kwargs):
        raise AssertionError("meeting notes must not use the network")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    runner, source, _ = make_runner(speech_and_silence(), Scripted(texts=[CANARY]))
    await runner.start()
    await wait_until_read(source)
    lines = await runner.stop()
    assert [line.text for line in lines] == [CANARY]
    assert list(tmp_path.rglob("*")) == []
    assert CANARY not in caplog.text


# --- the mic feed -----------------------------------------------------------------
async def test_router_mic_gives_frames_in_order_and_keeps_only_the_newest_when_full():
    feed = RouterMicSource(max_frames=3)
    feed.push(tone(0.9))  # not started: nothing is kept
    feed.start()
    for level in (0.1, 0.2, 0.3, 0.4):
        feed.push(tone(level))
    got = [float((await feed.read())[0]) for _ in range(3)]
    assert got == pytest.approx([0.2, 0.3, 0.4])


async def test_stopping_the_mic_feed_wakes_a_waiting_read_and_ignores_later_frames():
    feed = RouterMicSource()
    feed.start()
    waiting = asyncio.create_task(feed.read())
    await settle()
    feed.stop()
    with pytest.raises(CaptureUnavailable):
        await waiting
    feed.push(tone(0.5))
    assert not feed._frames


async def test_notes_use_the_open_mic_instead_of_opening_it_again(monkeypatch, tmp_path):
    def opened(*_args, **_kwargs):
        raise AssertionError("the microphone was opened a second time")

    monkeypatch.setattr("arvex.audio.Microphone", opened)
    monkeypatch.setenv("ARVEX_NOTES_SOURCE", "mic")
    feed = RouterMicSource()
    capture = build_capture(Settings.from_env(tmp_path / "missing.env"), lambda _: None, feed)
    capture.start()
    feed.push(tone(0.3))
    assert [f async for f in _first(capture)] != []
    capture.stop()


def test_the_source_asked_for_wins_over_the_settings(monkeypatch, tmp_path):
    monkeypatch.setenv("ARVEX_NOTES_SOURCE", "both")
    settings = Settings.from_env(tmp_path / "missing.env")
    mic_only = build_capture(settings, lambda _: None, RouterMicSource(), "mic")
    assert mic_only.source == "mic" and mic_only._devices["system"] is None
    pc_only = build_capture(settings, lambda _: None, RouterMicSource(), "pc")
    assert pc_only.source == "pc" and pc_only._devices["mic"] is None


async def _first(capture):
    async for frame in capture.mixed():
        yield frame
        return


# --- settings and the two small additions -------------------------------------------
def test_notes_model_default_and_override(monkeypatch, tmp_path):
    monkeypatch.delenv("ARVEX_NOTES_MODEL", raising=False)
    assert Settings.from_env(tmp_path / "missing.env").notes_model == "base.en"
    monkeypatch.setenv("ARVEX_NOTES_MODEL", "small.en")
    assert Settings.from_env(tmp_path / "missing.env").notes_model == "small.en"


def test_cpu_threads_reach_the_model_and_the_default_leaves_it_alone(monkeypatch):
    seen = []

    class WhisperModel:
        def __init__(self, name, device, compute_type, **extra):
            seen.append(extra)
            self.model = types.SimpleNamespace(device="cpu")

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=WhisperModel))
    WhisperTranscriber("base.en", device="cpu", cpu_threads=2).load()
    WhisperTranscriber("base.en", device="cpu").load()
    assert seen == [dict(cpu_threads=2), {}]


def test_flush_returns_the_speech_in_progress_then_starts_over():
    seg = SpeechSegmenter(SegmenterConfig(silence_seconds=0.5))
    for frame in quiet(50) + loud(40):
        assert seg.process(frame) is None
    audio = seg.flush()
    assert audio is not None and len(audio) >= 40 * FRAME_SAMPLES
    assert not seg.in_speech and seg.flush() is None


def test_flush_drops_a_click():
    seg = SpeechSegmenter(SegmenterConfig(silence_seconds=0.5))
    for frame in quiet(50) + loud(3):
        seg.process(frame)
    assert seg.flush() is None


def test_a_different_notes_model_gets_its_own_transcriber_with_two_threads(monkeypatch, tmp_path):
    from arvex.main import build_notes_runner_factory

    monkeypatch.setenv("ARVEX_NOTES_SOURCE", "mic")
    monkeypatch.setenv("ARVEX_WHISPER_MODEL", "small.en")
    monkeypatch.setenv("ARVEX_NOTES_MODEL", "base.en")
    settings = Settings.from_env(tmp_path / "missing.env")
    main = WhisperTranscriber("small.en")
    session = NotesSession("", 3600, Clock())
    own = build_notes_runner_factory(settings, main)(session, RouterMicSource(), "mic", lambda _: None, lambda: None)
    assert own._worker._transcriber is not main
    assert (own._worker._transcriber.model_name, own._worker._transcriber.cpu_threads) == ("base.en", 2)
    monkeypatch.setenv("ARVEX_NOTES_MODEL", "small.en")
    same = build_notes_runner_factory(Settings.from_env(tmp_path / "missing.env"), main)(
        session, RouterMicSource(), "mic", lambda _: None, lambda: None)
    assert same._worker._transcriber is main  # one copy, one decode lock


def test_transcript_line_render():
    assert TranscriptLine(754.9, 760, "hello").render() == "[00:12:34] hello"
    assert TranscriptLine(3725, 3730, "x").render() == "[01:02:05] x"
