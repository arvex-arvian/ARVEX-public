import asyncio
import io
import sys
import types
import wave

import numpy as np
import pytest

from arvex import tts
from arvex.tts import (
    KOKORO_FILES,
    EdgeSynthesizer,
    FallbackSynthesizer,
    KokoroSynthesizer,
    download_local_voice,
    estimate_audio_seconds,
    estimate_mp3_seconds,
    is_wav,
    to_wav,
)


def fake_edge_tts(monkeypatch, chunks):
    calls = []

    class Communicate:
        def __init__(self, text, voice, rate="+0%", pitch="+0Hz"):
            calls.append((text, voice, rate, pitch))

        async def stream(self):
            for chunk in chunks:
                yield chunk

    monkeypatch.setitem(sys.modules, "edge_tts", types.SimpleNamespace(Communicate=Communicate))
    return calls


async def test_synthesize_joins_audio_chunks(monkeypatch):
    calls = fake_edge_tts(monkeypatch, [
        {"type": "audio", "data": b"ab"},
        {"type": "SentenceBoundary", "text": "Hi"},
        {"type": "audio", "data": b"cd"},
    ])
    audio = await EdgeSynthesizer("en-GB-RyanNeural", "+5%", "-2Hz").synthesize("Hello sir")
    assert audio == b"abcd"
    assert calls == [("Hello sir", "en-GB-RyanNeural", "+5%", "-2Hz")]


async def test_empty_audio_raises(monkeypatch):
    fake_edge_tts(monkeypatch, [])
    with pytest.raises(RuntimeError, match="no audio"):
        await EdgeSynthesizer().synthesize("Hello")


def test_estimate_duration():
    assert estimate_mp3_seconds(b"x" * 12000) == pytest.approx(2.0)


def test_wav_duration_and_format():
    audio = to_wav(np.zeros(24000, dtype=np.float32), 24000)
    assert is_wav(audio) and not is_wav(b"ID3 mp3 bytes")
    assert estimate_audio_seconds(audio) == pytest.approx(1.0)
    assert estimate_audio_seconds(b"x" * 12000) == pytest.approx(2.0)  # MP3 from Edge
    with wave.open(io.BytesIO(to_wav(np.array([2.0, -2.0]), 16000))) as clip:
        assert clip.getsampwidth() == 2 and clip.getnchannels() == 1
        assert np.frombuffer(clip.readframes(2), "<i2").tolist() == [32767, -32767]  # clipped, not wrapped


def fake_voice_files(model_dir):
    model_dir.mkdir(parents=True, exist_ok=True)
    for name in KOKORO_FILES:
        (model_dir / name).write_bytes(b"model")


def fake_kokoro(monkeypatch):
    calls = []

    class Kokoro:
        def __init__(self, model_path, voices_path):
            calls.append(("load", model_path.endswith(KOKORO_FILES[0]), voices_path.endswith(KOKORO_FILES[1])))

        def create(self, text, voice, speed=1.0, lang="en-us"):
            calls.append((text, voice, speed, lang))
            return np.zeros(2400, dtype=np.float32), 24000

    monkeypatch.setitem(sys.modules, "kokoro_onnx", types.SimpleNamespace(Kokoro=Kokoro))
    return calls


async def test_local_voice_speaks_british_wav_and_loads_once(monkeypatch, tmp_path):
    calls = fake_kokoro(monkeypatch)
    fake_voice_files(tmp_path)
    voice = KokoroSynthesizer(tmp_path, "bm_lewis")
    assert voice.ready
    first, second = await asyncio.gather(voice.synthesize("Good day, sir."), voice.synthesize("All well."))
    assert is_wav(first) and estimate_audio_seconds(second) == pytest.approx(0.1)
    assert calls == [("load", True, True), ("Good day, sir.", "bm_lewis", 1.0, "en-gb"),
                     ("All well.", "bm_lewis", 1.0, "en-gb")]


async def test_local_voice_without_files_says_how_to_get_them(tmp_path):
    voice = KokoroSynthesizer(tmp_path / "missing")
    assert not voice.ready
    with pytest.raises(RuntimeError, match="--download-voice"):
        await voice.synthesize("Hello")


class Voice:
    def __init__(self, name, fail=False, delay=0.0):
        self.name, self.fail, self.delay, self.calls = name, fail, delay, 0

    async def synthesize(self, text):
        self.calls += 1
        await asyncio.sleep(self.delay)
        if self.fail:
            raise ConnectionError("voice service unreachable")
        return f"{self.name}:{text}".encode()


class Backup(Voice):
    ready = True


async def test_fallback_uses_edge_while_it_works():
    edge, local = Voice("edge"), Backup("local")
    voice = FallbackSynthesizer(edge, local)
    assert await voice.synthesize("Hi") == b"edge:Hi"
    assert local.calls == 0


async def test_fallback_speaks_locally_when_edge_fails_then_stays_local(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(tts.time, "monotonic", lambda: now[0])
    edge, local = Voice("edge", fail=True), Backup("local")
    voice = FallbackSynthesizer(edge, local, failures_to_switch=2, stay_seconds=300, retries=0)
    assert await voice.synthesize("One") == b"local:One"
    assert not voice.on_backup  # one failure could be a blip: try Edge again next time
    assert await voice.synthesize("Two") == b"local:Two"
    assert voice.on_backup and edge.calls == 2
    assert await voice.synthesize("Three") == b"local:Three"
    assert edge.calls == 2  # not waiting on a service that is down
    edge.fail = False
    now[0] += 301
    assert await voice.synthesize("Four") == b"edge:Four"


async def test_fallback_counts_only_failures_in_a_row():
    edge, local = Voice("edge", fail=True), Backup("local")
    voice = FallbackSynthesizer(edge, local, failures_to_switch=2, retry_wait=0)
    await voice.synthesize("One")
    edge.fail = False
    await voice.synthesize("Two")
    edge.fail = True
    await voice.synthesize("Three")
    assert not voice.on_backup


class Blip(Voice):
    """Fails the first `blips` calls, like a dropped connection, then works."""

    def __init__(self, name, blips=1):
        super().__init__(name)
        self.blips = blips

    async def synthesize(self, text):
        self.fail = self.calls < self.blips
        return await super().synthesize(text)


async def test_a_short_edge_blip_keeps_the_edge_voice(caplog):
    edge, local = Blip("edge", blips=1), Backup("local")
    voice = FallbackSynthesizer(edge, local, retry_wait=0)
    assert await voice.synthesize("Hi") == b"edge:Hi"
    assert local.calls == 0 and edge.calls == 2
    assert not any(r.exc_info for r in caplog.records if r.levelname == "WARNING")


async def test_a_real_outage_falls_back_with_one_short_warning(caplog):
    edge, local = Voice("edge", fail=True), Backup("local")
    voice = FallbackSynthesizer(edge, local, retry_wait=0)
    assert await voice.synthesize("Hi") == b"local:Hi"
    assert edge.calls == 3  # the first try and two retries
    warnings = [r for r in caplog.records if r.levelname == "WARNING"]
    assert len(warnings) == 1 and warnings[0].exc_info is None
    message = warnings[0].getMessage()  # the warning names the error in one line, no traceback
    assert "online voice dropped" in message and "ConnectionError: voice service unreachable" in message



async def test_fallback_gives_up_on_a_slow_edge():
    edge, local = Voice("edge", delay=1.0), Backup("local")
    voice = FallbackSynthesizer(edge, local, primary_timeout=0.05)
    assert await voice.synthesize("Hi") == b"local:Hi"
    assert edge.calls == 1  # a timeout already took long enough: not retried


async def test_fallback_without_backup_files_raises_the_edge_error():
    local = Backup("local")
    local.ready = False
    with pytest.raises(ConnectionError):
        await FallbackSynthesizer(Voice("edge", fail=True), local, retry_wait=0).synthesize("Hi")


def sha(data):
    import hashlib

    return hashlib.sha256(data).hexdigest()


def test_download_local_voice_keeps_files_it_already_has(monkeypatch, tmp_path):
    fetched = []

    class Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def urlopen(url, timeout):
        fetched.append(url.rsplit("/", 1)[1])
        return Response(b"data")

    monkeypatch.setattr(tts.urllib.request, "urlopen", urlopen)
    hashes = {KOKORO_FILES[0]: sha(b"done"), KOKORO_FILES[1]: sha(b"data")}
    (tmp_path / KOKORO_FILES[0]).write_bytes(b"done")
    download_local_voice(tmp_path, progress=lambda _msg: None, hashes=hashes)
    assert fetched == [KOKORO_FILES[1]]
    assert (tmp_path / KOKORO_FILES[1]).read_bytes() == b"data"
    assert not list(tmp_path.glob("*.part"))

    (tmp_path / KOKORO_FILES[0]).write_bytes(b"broken")  # a damaged file is downloaded again
    fetched.clear()
    with pytest.raises(OSError, match="checksum"):  # the fake server sends b"data", not b"done"
        download_local_voice(tmp_path, progress=lambda _msg: None, hashes=hashes)
    assert fetched == [KOKORO_FILES[0]]
    assert not list(tmp_path.glob("*.part"))


def test_download_stops_when_a_file_is_far_too_big(monkeypatch, tmp_path):
    class Endless(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, size=-1):
            return b"x" * 1024

    monkeypatch.setattr(tts, "MAX_DOWNLOAD_BYTES", 10_000)
    monkeypatch.setattr(tts.urllib.request, "urlopen", lambda url, timeout: Endless())
    with pytest.raises(OSError, match="bigger than expected"):
        download_local_voice(tmp_path, progress=lambda _msg: None)
    assert not list(tmp_path.iterdir())


def test_cut_download_leaves_no_file(monkeypatch, tmp_path):
    class Broken(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, size=-1):
            raise ConnectionResetError("cut")

    monkeypatch.setattr(tts.urllib.request, "urlopen", lambda url, timeout: Broken())
    with pytest.raises(OSError):
        download_local_voice(tmp_path, progress=lambda _msg: None)
    assert not list(tmp_path.iterdir())


async def test_on_backup_a_failing_local_voice_goes_back_to_edge(monkeypatch):
    edge, local = Voice("edge", fail=True), Backup("local")
    voice = FallbackSynthesizer(edge, local, failures_to_switch=1, retry_wait=0)
    await voice.synthesize("One")
    assert voice.on_backup
    edge.fail, local.fail = False, True  # Edge is back, and the local voice broke
    assert await voice.synthesize("Two") == b"edge:Two"
    assert not voice.on_backup


async def test_a_cancelled_sentence_still_blocks_the_next_one(monkeypatch, tmp_path):
    import threading

    fake_kokoro(monkeypatch)
    fake_voice_files(tmp_path)
    voice = KokoroSynthesizer(tmp_path)
    voice._load()
    started, release = threading.Event(), threading.Event()
    running = []
    create = voice._kokoro.create

    def slow_create(text, **kwargs):
        running.append(text)
        assert len(running) == 1, "two sentences ran at once"
        started.set()
        release.wait(5)
        running.remove(text)
        return create(text, **kwargs)

    voice._kokoro.create = slow_create
    first = asyncio.create_task(voice.synthesize("first"))
    await asyncio.to_thread(started.wait, 5)
    first.cancel()  # the user interrupted; the thread keeps going
    second = asyncio.create_task(voice.synthesize("second"))
    await asyncio.sleep(0.05)
    release.set()
    assert is_wav(await second)
