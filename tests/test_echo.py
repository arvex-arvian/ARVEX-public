"""Echo cancelling (#526): the PC's own sound is taken out of the mic, so ARVEX hears the user over its voice."""

import numpy as np

from arvex.assistant import ECHO_BARGE_CONFIG
from arvex.audio import FRAME_SAMPLES, SAMPLE_RATE, BargeInDetector, NoiseFloor
from arvex.echo import EchoCanceller, ReferenceBuffer, SampleClock

from .test_assistant import running  # noqa: F401  (a fixture)

N = FRAME_SAMPLES
SR = SAMPLE_RATE


def voice(seconds, seed, level=0.3):
    """Speech-like test sound: smoothed noise that comes and goes like syllables."""
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    noise = np.convolve(rng.standard_normal(n), np.ones(8) / 8, "same")
    syllables = (np.sin(2 * np.pi * 3 * np.arange(n) / SR) > 0) * 0.8 + 0.2
    return (noise * syllables * level).astype(np.float32)


def room(ref, delay_seconds=0.12, gain=0.6):
    """What the laptop mic hears of the speakers: late, with a short room echo."""
    rng = np.random.default_rng(7)
    tail = int(0.04 * SR)
    response = np.exp(-np.arange(tail) / (0.01 * SR)) * rng.standard_normal(tail) * gain / 2
    response[0] = gain
    late = np.concatenate([np.zeros(int(delay_seconds * SR)), ref])
    return np.convolve(late, response)[:len(ref)].astype(np.float32)


def run(ref, mic, start=100.0, jitter=0.003, skip_reference=None):
    """Feed both streams frame by frame, timed like the audio threads would (with a little jitter)."""
    rng = np.random.default_rng(3)
    buffer = ReferenceBuffer()
    canceller = EchoCanceller(buffer, threaded=False)
    out = []
    for i in range(len(ref) // N):
        now = start + (i + 1) * N / SR
        block = slice(i * N, (i + 1) * N)
        if skip_reference is None or not skip_reference(i * N / SR):
            buffer.add(ref[block], now + jitter * rng.standard_normal())
        out.append(canceller.process(mic[block], now + jitter * rng.standard_normal()))
    return np.concatenate(out), canceller


def db(a, b):
    return 10 * np.log10(np.mean(a.astype(np.float64) ** 2) / np.mean(b.astype(np.float64) ** 2))


def seconds(a, b):
    return slice(int(a * SR), int(b * SR))


def test_finds_the_speaker_delay_and_takes_the_echo_out():
    ref = voice(6, 1)
    mic = room(ref) + np.float32(0.001) * np.random.default_rng(2).standard_normal(len(ref)).astype(np.float32)
    out, canceller = run(ref, mic)
    assert 0.05 < canceller.delay <= 0.12  # starts at or before the direct path
    assert db(mic[seconds(4, 6)], out[seconds(4, 6)]) > 15  # the echo is at least 15 dB quieter


def test_keeps_the_users_voice_while_arvex_talks():
    ref = voice(8, 1)
    user = np.zeros_like(ref)
    user[seconds(6, 7)] = voice(1, 5, level=0.15)
    mic = room(ref) + user
    out, _ = run(ref, mic)
    during = seconds(6, 7)
    assert abs(db(out[during], user[during])) < 2  # what's left is the user, not ARVEX
    assert db(mic[during], user[during]) > 6  # though in the mic ARVEX was much louder


def test_silence_windows_doesnt_deliver_keeps_the_timing():
    ref = voice(9, 1)
    ref[seconds(4, 5)] = 0.0  # nothing plays for a second...
    mic = room(ref)
    out, _ = run(ref, mic, skip_reference=lambda t: 4.0 <= t < 5.0)  # ...and Windows sends no blocks
    assert db(mic[seconds(6, 9)], out[seconds(6, 9)]) > 15


def test_nothing_playing_leaves_the_mic_alone():
    mic = voice(2, 4)
    out, _ = run(np.zeros_like(mic), mic)
    assert np.allclose(out, mic[:len(out)], atol=1e-6)


def test_a_cut_in_over_loud_echo_is_heard_within_a_quarter_second():
    ref = voice(10, 1, level=0.5)  # loud speakers: the echo is louder than the user
    user = np.zeros_like(ref)
    user[seconds(8, 9)] = voice(1, 5, level=0.2)
    mic = room(ref) + user
    out, _ = run(ref, mic)
    detector = BargeInDetector(NoiseFloor(), ECHO_BARGE_CONFIG)
    fired = []
    first = int(5.0 * SR) // N
    for i in range(first, len(out) // N):
        t = i * N / SR
        if i in (first, first + int(2.0 * SR) // N):
            detector.start_clip()  # a new sentence at 5 s and 7 s
        if detector.process(out[i * N:(i + 1) * N]):
            fired.append(t)
    assert fired and 8.0 <= fired[0] <= 8.25  # never on the echo alone, and soon after the user starts


def test_sample_clock_ignores_jitter_and_restarts_after_a_pause():
    clock = SampleClock()
    assert clock.stamp(N, 10.03) == 10.0
    assert clock.jumped
    assert abs(clock.stamp(N, 10.065) - 10.03) < 1e-9  # 5 ms late: still counted
    assert not clock.jumped
    assert abs(clock.stamp(N, 12.03) - 12.0) < 1e-9  # two seconds gone: a new anchor
    assert clock.jumped


def test_reference_window_by_time():
    buffer = ReferenceBuffer()
    buffer.add(np.arange(N, dtype=np.float32), now=10.03)
    window = buffer.window(10.03, 2 * N)
    assert np.all(window[:N] == 0) and np.array_equal(window[N:], np.arange(N, dtype=np.float32))
    assert np.all(buffer.window(20.0, N) == 0)  # later than anything recorded


async def test_the_mic_is_cleaned_before_anything_listens(running):  # noqa: F811
    from arvex.assistant import Assistant

    from .fakes import FakeBrain, FakeMic, FakeSynth, FakeTranscriber, RecordingHub
    from .test_assistant import wait_for

    class HalfEcho:
        def __init__(self):
            self.frames = 0

        def process(self, frame, now=None):
            self.frames += 1
            return frame * 0.5

    hub, mic, echo = RecordingHub(), FakeMic(), HalfEcho()
    assistant = running(Assistant(hub, FakeBrain(), FakeSynth(), FakeTranscriber([]), mic, echo=echo))
    await wait_for(lambda: hub.states() == ["idle"])
    mic.silence(0.3)
    await wait_for(lambda: echo.frames == 10)
    assert assistant._barge.config == ECHO_BARGE_CONFIG


async def test_echo_cancelling_is_off_when_the_pc_sound_cant_be_recorded(monkeypatch):
    from types import SimpleNamespace

    from arvex import main
    from arvex.startup import wiring

    class Broken:
        def __init__(self, *args, **kwargs):
            pass

        def start(self):
            raise RuntimeError("no loopback")

    assistant = SimpleNamespace(mic=object(), echo=None)
    settings = SimpleNamespace(echo_cancel=True, notes_loopback_device=None)
    monkeypatch.setattr(main.sys, "platform", "win32")
    monkeypatch.setattr(wiring, "PcSoundReference", Broken)
    assert await main.start_echo_cancelling(settings, assistant) is None
    assert assistant.echo is None


def test_losing_the_pc_sound_goes_back_to_the_cautious_barge_in():
    from arvex.assistant import Assistant
    from arvex.audio import BargeInConfig

    from .fakes import FakeBrain, FakeSynth, RecordingHub

    assistant = Assistant(RecordingHub(), FakeBrain(), FakeSynth(), echo=EchoCanceller(ReferenceBuffer()))
    assert assistant._barge.config == ECHO_BARGE_CONFIG
    assistant.stop_echo_cancelling()
    assert assistant.echo is None and assistant._barge.config == BargeInConfig()


def test_the_delay_search_on_its_worker_thread_finds_the_same_delay():

    ref = voice(4, 1)
    mic = room(ref)
    buffer = ReferenceBuffer()
    canceller = EchoCanceller(buffer)
    for i in range(len(ref) // N):
        now = 100.0 + (i + 1) * N / SR
        buffer.add(ref[i * N:(i + 1) * N], now)
        canceller.process(mic[i * N:(i + 1) * N], now)
        if canceller._search is not None:
            canceller._search.result()  # in real time the next frame comes 30 ms later
    assert 0.05 < canceller.delay <= 0.12


def test_microphone_read_returns_the_frame_and_its_time():
    import asyncio

    from arvex.audio import Microphone

    async def go():
        mic = Microphone()
        mic._put((12.5, np.ones(N, dtype=np.float32), False))
        frame = await mic.read()
        return frame, mic.last_time

    frame, when = asyncio.run(go())
    assert when == 12.5 and frame.shape == (N,)


def test_muted_and_skipped_mic_frames_still_arrive_marked_ignored():
    """So echo cancelling keeps the mic's timing across mutes (#799)."""
    import asyncio

    from arvex.audio import Microphone

    async def go():
        mic = Microphone()
        frame = np.ones(N, dtype=np.float32)
        mic._put((1.0, frame, True))  # while ARVEX thinks
        mic._put((1.03, frame, False))
        mic.skip_queued()  # the mode changed: what's queued is stale
        mic._put((1.06, frame, False))
        ignored = []
        for _ in range(3):
            await mic.read()
            ignored.append(mic.last_ignored)
        return ignored

    assert asyncio.run(go()) == [True, True, False]


def fake_capture(device, out, stop):
    """Stands in for the PC sound recorder process: three blocks, then it stops."""
    import time

    out.put(("ready", "Fake speakers"))
    for k in range(3):
        out.put(("sound", time.monotonic(), np.full(N, 0.1 * (k + 1), dtype=np.float32)))
    stop.wait(5)


def failing_capture(device, out, stop):
    out.put(("error", "RuntimeError: no loopback"))


def crashing_capture(device, out, stop):
    import os
    import time

    out.put(("ready", "Fake speakers"))
    time.sleep(0.5)  # let the queue's feeder thread send it
    os._exit(3)  # like the native crash on the PC: no Python error, the process just dies


def test_pc_sound_is_recorded_in_its_own_process():
    import time

    from arvex.echo import PcSoundReference

    buffer = ReferenceBuffer()
    reference = PcSoundReference(buffer, target=fake_capture)
    reference.start()
    try:
        deadline = time.monotonic() + 5
        while not buffer.window(time.monotonic(), 3 * N).any() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert buffer.window(time.monotonic(), 3 * N).any()
    finally:
        reference.stop()


def test_a_recorder_that_cant_open_the_sound_fails_start():
    import pytest

    from arvex.echo import PcSoundReference

    with pytest.raises(RuntimeError, match="no loopback"):
        PcSoundReference(ReferenceBuffer(), target=failing_capture).start()


def test_a_crashed_recorder_only_turns_echo_cancelling_off():
    import threading

    from arvex.echo import PcSoundReference

    lost = threading.Event()
    reference = PcSoundReference(ReferenceBuffer(), on_lost=lost.set, target=crashing_capture)
    reference.start()
    try:
        assert lost.wait(10)
    finally:
        reference.stop()


def silent_capture(device, out, stop):
    stop.wait(5)  # never says it's ready


def test_a_recorder_that_never_answers_fails_start(monkeypatch):
    import pytest

    import arvex.echo
    from arvex.echo import PcSoundReference

    monkeypatch.setattr(arvex.echo, "READY_TIMEOUT_SECONDS", 0.5)
    with pytest.raises(RuntimeError, match="no answer"):
        PcSoundReference(ReferenceBuffer(), target=silent_capture).start()


def test_stop_ends_a_recorder_that_is_still_recording():
    from arvex.echo import PcSoundReference

    reference = PcSoundReference(ReferenceBuffer(), target=fake_capture)
    reference.start()
    process = reference._process
    reference.stop()
    assert not process.is_alive()


class BrokenBuffer(ReferenceBuffer):
    def add(self, samples, now=None):
        raise ValueError("bad block")


def test_a_reader_error_turns_echo_cancelling_off():
    import threading

    from arvex.echo import PcSoundReference

    lost = threading.Event()
    reference = PcSoundReference(BrokenBuffer(), on_lost=lost.set, target=fake_capture)
    reference.start()
    try:
        assert lost.wait(10)
    finally:
        reference.stop()


def test_the_recorder_process_does_not_load_the_rest_of_arvex():
    """A spawned child re-runs arvex/__main__.py as "__mp_main__"; it must not import arvex.main (#692)."""
    import subprocess
    import sys

    # Each of these broke soundcard's loopback on Dilshan's PC when loaded before it.
    heavy = ["arvex.main", "faster_whisper", "mss", "webview", "sounddevice"]
    code = ("import runpy, sys; runpy.run_module('arvex', run_name='__mp_main__'); import arvex.echo; "
            f"print([m for m in {heavy!r} if m in sys.modules])")
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "[]"


class FakeStream:
    def __init__(self, callback, frames):
        self.callback, self.frames, self.closed = callback, frames, False

    def start_stream(self):
        self.started = True

    def stop_stream(self):
        pass

    def close(self):
        self.closed = True


class FakePyAudio:
    """Stands in for pyaudiowpatch: a 48 kHz stereo loopback whose callback the test drives."""

    paFloat32, paContinue, paComplete = 1, 0, 1
    streams: list = []

    def __init__(self):
        self.terminated = False

    def get_default_wasapi_loopback(self):
        return {"index": 7, "name": "Speakers [Loopback]", "defaultSampleRate": 48000.0, "maxInputChannels": 2}

    def get_loopback_device_info_generator(self):
        yield {"index": 5, "name": "Headphones [Loopback]", "defaultSampleRate": 44100.0, "maxInputChannels": 2}
        yield self.get_default_wasapi_loopback()

    def open(self, **kwargs):
        assert kwargs["input_device_index"] == 7 and kwargs["input"]
        stream = FakeStream(kwargs["stream_callback"], kwargs["frames_per_buffer"])
        if kwargs.get("start", True):  # PortAudio starts calling back at once, before "ready" could be sent
            stream.callback(np.zeros((1440, 2), dtype=np.float32).tobytes(), 1440, {}, 0)
        FakePyAudio.streams.append(stream)
        return stream

    def terminate(self):
        self.terminated = True


def run_capture(monkeypatch, out, device=None):
    import sys
    import threading
    import types

    from arvex.echo import capture_pc_sound

    fake = types.ModuleType("pyaudiowpatch")
    fake.PyAudio = FakePyAudio
    for name in ("paFloat32", "paContinue", "paComplete"):
        setattr(fake, name, getattr(FakePyAudio, name))
    monkeypatch.setitem(sys.modules, "pyaudiowpatch", fake)
    FakePyAudio.streams = []
    stop = threading.Event()
    worker = threading.Thread(target=capture_pc_sound, args=(device, out, stop))
    worker.start()
    first = out.get(timeout=5)
    stream = FakePyAudio.streams[0]
    return first, stream, stop, worker


def test_the_pc_sound_recorder_sends_16k_mono_blocks(monkeypatch):
    import queue

    out = queue.Queue()
    first, stream, stop, worker = run_capture(monkeypatch, out)
    try:
        assert first == ("ready", "Speakers [Loopback]")  # even with sound playing as it opens
        assert stream.frames == 1440  # 30 ms at 48 kHz
        block = np.full((1440, 2), 0.5, dtype=np.float32)
        assert stream.callback(block.tobytes(), 1440, {}, 0) == (None, FakePyAudio.paContinue)
        kind, when, samples = out.get(timeout=1)
        assert kind == "sound" and samples.shape == (N,) and abs(float(samples[N // 2]) - 0.5) < 1e-3
    finally:
        stop.set()
        worker.join(5)
    assert stream.closed


def test_the_pc_sound_recorder_picks_a_named_output(monkeypatch):
    import queue

    out = queue.Queue()
    first, _, stop, worker = run_capture(monkeypatch, out, device="speakers")
    stop.set()
    worker.join(5)
    assert first == ("ready", "Speakers [Loopback]")


def test_the_pc_sound_recorder_stops_when_nobody_reads(monkeypatch):
    import queue

    out = queue.Queue(maxsize=1)
    first, stream, stop, worker = run_capture(monkeypatch, out)
    block = np.zeros((1440, 2), dtype=np.float32).tobytes()
    stream.callback(block, 1440, {}, 0)  # fills the queue
    assert stream.callback(block, 1440, {}, 0) == (None, FakePyAudio.paComplete)
    worker.join(5)
    assert not worker.is_alive() and stream.closed


def test_the_pc_sound_recorder_picks_an_output_by_number():
    from arvex.echo import _pick_loopback

    assert _pick_loopback(FakePyAudio(), "1")["index"] == 7
    assert _pick_loopback(FakePyAudio(), "")["index"] == 7


def test_an_unknown_output_is_an_error():
    import pytest

    from arvex.echo import _pick_loopback

    with pytest.raises(RuntimeError, match="no output device"):
        _pick_loopback(FakePyAudio(), "bluetooth")


def test_a_bad_block_is_reported_and_stops_the_recorder(monkeypatch):
    import queue

    out = queue.Queue()
    first, stream, stop, worker = run_capture(monkeypatch, out)
    assert stream.callback(b"\x00" * 6, 1, {}, 0) == (None, FakePyAudio.paComplete)  # not whole stereo frames
    kind, message = out.get(timeout=1)
    worker.join(5)
    assert kind == "error" and "ValueError" in message
    assert not worker.is_alive() and stream.closed


def test_a_new_echo_delay_must_be_found_twice_before_the_filter_moves():
    from arvex.echo import EchoCanceller

    canceller = EchoCanceller(ReferenceBuffer(), threaded=False)
    canceller._use_delay((0.06, 30.0))
    assert canceller.delay == 0.06  # the first delay is taken at once
    canceller._weights[:] = 1.0  # stands for what the filter learned
    canceller._use_delay((0.45, 16.0))  # a one-off false match
    canceller._use_delay((0.07, 25.0))  # close enough to the current one
    assert canceller.delay == 0.06 and canceller._weights.any()
    canceller._use_delay((0.45, 16.0))
    canceller._use_delay((0.20, 18.0))  # different again: still nothing confirmed
    assert canceller.delay == 0.06 and canceller._weights.any()
    canceller._use_delay((0.21, 18.0))  # found twice running: move there
    assert canceller.delay == 0.21 and not canceller._weights.any()
    canceller._use_delay((0.45, 16.0))
    canceller._use_delay(None)  # nothing clear in between: the count starts again
    canceller._use_delay((0.45, 16.0))
    assert canceller.delay == 0.21


def test_a_weak_match_never_replaces_the_echo_delay():
    from arvex.echo import EchoCanceller

    canceller = EchoCanceller(ReferenceBuffer(), threaded=False)
    canceller._use_delay((0.06, 30.0))
    canceller._use_delay((0.48, 14.5))  # the PC's false matches: one clear, then weak
    canceller._use_delay((0.47, 6.8))
    canceller._use_delay((0.47, 6.8))
    assert canceller.delay == 0.06
    canceller._use_delay(None)
    canceller._use_delay((0.47, 10.0))
    canceller._use_delay((0.47, 10.0))  # exactly clear enough, twice running
    assert canceller.delay == 0.47


def test_a_weak_but_steady_echo_delay_wins_in_the_end():
    from arvex.echo import DELAY_WEAK_REPEATS, EchoCanceller

    canceller = EchoCanceller(ReferenceBuffer(), threaded=False)
    canceller._use_delay((0.06, 30.0))
    for _ in range(DELAY_WEAK_REPEATS - 1):  # say the speakers changed and the new delay only peaks weakly
        canceller._use_delay((0.25, 7.0))
    assert canceller.delay == 0.06
    canceller._use_delay((0.25, 7.0))
    assert canceller.delay == 0.25


def test_a_delay_at_the_end_of_the_search_is_ignored():
    """On Dilshan's PC every 480-500 ms match was false (the real delay is ~100 ms)."""
    from arvex.echo import DELAY_MAX_SECONDS, find_delay

    rng = np.random.default_rng(3)
    span = int(DELAY_MAX_SECONDS * 16000)
    ref = rng.standard_normal(16000 + span).astype(np.float32)
    assert find_delay(ref[:16000], ref) is None  # mic lags the PC's sound by the whole search range
    found = find_delay(ref[span - 1600:span - 1600 + 16000], ref)  # 100 ms
    assert found is not None and abs(found[0] + 0.03 - 0.1) < 0.002


def flaky_capture(device, out, stop):
    """#2130: the first recorder dies like the PC's did; the next one (the flag file now there) records again."""
    import os
    import time

    if not os.path.exists(device):
        open(device, "w").close()
        out.put(("ready", "Fake speakers"))
        time.sleep(0.5)
        os._exit(3)
    fake_capture(device, out, stop)


def dead_after_first_capture(device, out, stop):
    """#2130: dies, and every later start fails: the outage goes on."""
    import os

    if not os.path.exists(device):
        open(device, "w").close()
        crashing_capture(device, out, stop)
        return
    open(device, "a").write("x")
    out.put(("error", "RuntimeError: no loopback"))


def test_a_lost_recorder_is_started_again_and_echo_cancelling_comes_back(tmp_path, caplog):
    import logging
    import threading
    import time

    from arvex.echo import PcSoundReference

    caplog.set_level(logging.INFO, logger="arvex.echo")
    lost, back = threading.Event(), []
    first = ReferenceBuffer()
    reference = PcSoundReference(first, device=str(tmp_path / "flag"), on_lost=lost.set, on_back=back.append,
                                 target=flaky_capture, retry_seconds=(0.2,))
    reference.start()
    try:
        assert lost.wait(10)
        deadline = time.monotonic() + 15
        while not back and time.monotonic() < deadline:
            time.sleep(0.05)
        assert len(back) == 1 and back[0] is reference.buffer and back[0] is not first  # a fresh timeline
    finally:
        reference.stop()
    lines = [r.getMessage() for r in caplog.records]
    assert sum("Lost the PC's sound" in m for m in lines) == 1
    assert any("is back" in m and "after 1 tries" in m for m in lines)


def test_one_warning_per_outage_while_it_stays_gone(tmp_path, caplog):
    import logging
    import time

    from arvex.echo import PcSoundReference

    caplog.set_level(logging.WARNING, logger="arvex.echo")
    flag = tmp_path / "flag"
    reference = PcSoundReference(ReferenceBuffer(), device=str(flag), target=dead_after_first_capture,
                                 retry_seconds=(0.1,))
    reference.start()
    try:
        deadline = time.monotonic() + 20
        while (not flag.exists() or len(flag.read_text()) < 3) and time.monotonic() < deadline:
            time.sleep(0.1)
        assert len(flag.read_text()) >= 3  # three more starts tried
    finally:
        started = time.monotonic()
        reference.stop()
        assert time.monotonic() - started < 10  # a stop ends the wait between starts
    assert sum("Lost the PC's sound" in r.getMessage() for r in caplog.records) == 1


def test_the_waits_grow_and_the_last_repeats():
    from arvex.echo import RETRY_SECONDS

    assert list(RETRY_SECONDS) == sorted(RETRY_SECONDS) and RETRY_SECONDS[0] <= 5 and RETRY_SECONDS[-1] <= 900
