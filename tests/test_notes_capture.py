"""Meeting-notes capture, with fake audio sources: no microphone, speakers or PC sound needed."""

import asyncio
import logging

import numpy as np
import pytest

from arvex.audio import FRAME_SAMPLES, SegmenterConfig
from arvex.notes.capture import (
    AudioKeeper,
    CaptureUnavailable,
    DualCapture,
    meeting_dir,
    mix_frames,
)
from arvex.notes.messages import NOTHING_TO_HEAR, NOTICES
from arvex.notes.sources import Reblocker, to_mono_16k
from arvex.notes.transcribe import timed_chunks


class FakeSource:
    """Plays a list of frames, then waits. An entry that is an Exception is raised from read()."""

    def __init__(self, frames=(), fail_start=False, fail_restart=False):
        self.script = list(frames)
        self.fail_start = fail_start
        self.fail_restart = fail_restart
        self.starts = 0
        self.stops = 0
        self.open = False

    def start(self):
        self.starts += 1
        if self.fail_start or (self.fail_restart and self.starts > 1):
            raise OSError("device busy")
        self.open = True

    def stop(self):
        self.stops += 1
        self.open = False

    async def read(self):
        while not self.script:
            await asyncio.sleep(0.005)
        item = self.script.pop(0)
        await asyncio.sleep(0)
        if isinstance(item, Exception):
            raise item
        return item


def tone(level, n=FRAME_SAMPLES):
    return np.full(n, level, dtype=np.float32)


async def collect(capture, count, timeout=2.0):
    out = []

    async def run():
        async for item in capture.mixed():
            out.append(item)
            if len(out) >= count:
                return

    await asyncio.wait_for(run(), timeout)
    return out


def make(source, mic, loopback):
    notices = []
    return DualCapture(source, mic, loopback, notices.append), notices


async def test_mic_only_opens_only_the_mic():
    mic, loop = FakeSource([tone(0.2)] * 3), FakeSource([tone(0.4)] * 3)
    cap, notices = make("mic", mic, loop)
    cap.start()
    assert cap.sources == {"mic"} and mic.open and loop.starts == 0
    frames = await collect(cap, 3)
    assert np.allclose(frames[0], 0.2)
    cap.stop()
    assert loop.starts == 0 and not mic.open and notices == []


async def test_pc_only_opens_only_loopback():
    mic, loop = FakeSource([tone(0.2)] * 3), FakeSource([tone(0.4)] * 3)
    cap, _ = make("pc", mic, loop)
    cap.start()
    assert cap.sources == {"system"} and mic.starts == 0 and loop.open
    assert np.allclose((await collect(cap, 1))[0], 0.4)
    cap.stop()


async def test_both_mixes_to_mono_float32_halved():
    mic, loop = FakeSource([tone(0.2)] * 4), FakeSource([tone(0.4)] * 4)
    cap, notices = make("both", mic, loop)
    cap.start()
    assert cap.sources == {"mic", "system"}
    frames = await collect(cap, 4)
    assert all(f.dtype == np.float32 and f.shape == (FRAME_SAMPLES,) for f in frames)
    assert np.allclose(frames[0], 0.3)
    cap.stop()
    assert notices == [] and not mic.open and not loop.open


def test_mix_clips_and_stays_in_range():
    mixed = mix_frames([tone(1.0), tone(1.0)])
    assert mixed.max() <= 1.0
    assert mix_frames([tone(3.0)]).max() == 1.0


async def test_loopback_unavailable_falls_back_to_mic_and_says_so_once():
    mic = FakeSource([tone(0.1)] * 50)
    cap, notices = make("both", mic, FakeSource(fail_start=True))
    cap.start()
    assert cap.sources == {"mic"}
    assert len(await collect(cap, 50)) == 50
    assert notices == [NOTICES["loopback_missing"]]
    cap.stop()


async def test_loopback_missing_entirely_is_the_same_fallback():
    cap, notices = make("both", FakeSource([tone(0.1)]), None)
    cap.start()
    assert cap.sources == {"mic"} and notices == [NOTICES["loopback_missing"]]
    cap.stop()


async def test_mic_missing_continues_with_pc_sound():
    cap, notices = make("both", FakeSource(fail_start=True), FakeSource([tone(0.3)] * 5))
    cap.start()
    assert cap.sources == {"system"}
    await collect(cap, 5)
    assert notices == [NOTICES["mic_missing"]]
    cap.stop()


async def test_both_missing_does_not_start_and_leaves_nothing_open():
    mic, loop = FakeSource(fail_start=True), FakeSource(fail_start=True)
    cap, notices = make("both", mic, loop)
    with pytest.raises(CaptureUnavailable) as err:
        cap.start()
    assert str(err.value) == NOTHING_TO_HEAR
    assert not mic.open and not loop.open and cap.sources == frozenset()
    assert notices == []


@pytest.mark.parametrize("source, missing", [("mic", "mic"), ("pc", "loop")])
async def test_chosen_source_missing_has_nothing_to_fall_back_to(source, missing):
    mic = FakeSource(fail_start=missing == "mic")
    loop = FakeSource(fail_start=missing == "loop")
    cap, notices = make(source, mic, loop)
    with pytest.raises(CaptureUnavailable):
        cap.start()
    assert not mic.open and not loop.open and notices == []


async def test_a_quiet_loopback_is_not_waited_for():
    cap, notices = make("both", FakeSource([tone(0.2)] * 10), FakeSource())  # loopback delivers nothing
    cap.start()
    frames = await collect(cap, 5)
    assert np.allclose(frames[0], 0.2) and notices == []
    cap.stop()


async def test_lost_mid_meeting_reopens_once_then_drops_with_one_notice():
    loop = FakeSource([tone(0.2), OSError("gone")], fail_restart=True)
    mic = FakeSource([tone(0.1)] * 40)
    cap, notices = make("both", mic, loop)
    cap.start()
    await collect(cap, 20)
    assert cap.sources == {"mic"} and loop.starts == 2
    assert notices == [NOTICES["loopback_lost"]]
    cap.stop()


async def test_reopen_that_works_keeps_the_source():
    loop = FakeSource([tone(0.2), OSError("changed device")])
    cap, notices = make("both", FakeSource([tone(0.1)] * 5), loop)
    cap.start()
    loop.script.append(tone(0.2))
    await collect(cap, 3)
    assert cap.sources == {"mic", "system"} and loop.starts == 2 and notices == []
    cap.stop()


async def test_losing_the_last_source_ends_the_stream():
    cap, notices = make("pc", None, FakeSource([OSError("gone")], fail_restart=True))
    cap.start()

    async def drain():
        return [f async for f in cap.mixed()]

    assert await asyncio.wait_for(drain(), 2) == []
    assert notices == [NOTICES["loopback_lost"]]
    cap.stop()


async def test_stop_is_idempotent_and_ends_the_stream():
    mic = FakeSource([tone(0.1)] * 3)
    cap, _ = make("mic", mic, None)
    cap.start()
    cap.stop()
    cap.stop()
    assert not mic.open
    assert [f async for f in cap.mixed()] == []


def test_nothing_opens_before_start():
    mic, loop = FakeSource(), FakeSource()
    make("both", mic, loop)
    assert mic.starts == 0 and loop.starts == 0


def speech_and_silence():
    rng = np.random.default_rng(1)
    quiet = [(rng.standard_normal(FRAME_SAMPLES) * 0.001).astype(np.float32) for _ in range(50)]
    loud = [(rng.standard_normal(FRAME_SAMPLES) * 0.2).astype(np.float32) for _ in range(40)]
    return quiet + loud + quiet


async def run_meeting(keeper=None):
    cap, _ = make("both", FakeSource(speech_and_silence()), FakeSource())
    cap.start()
    chunks = []

    async def run():
        async for chunk in timed_chunks(cap, lambda: False, keeper, SegmenterConfig(max_seconds=30.0)):
            chunks.append(chunk.audio)
            return

    await asyncio.wait_for(run(), 3)
    cap.stop()
    return chunks


async def test_chunks_are_in_memory_and_no_audio_file_is_written(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    chunks = await run_meeting()
    assert len(chunks) == 1 and chunks[0].dtype == np.float32
    assert list(tmp_path.rglob("*")) == []


async def test_keep_audio_writes_only_under_the_meeting_folder(tmp_path):
    root = tmp_path / "data" / "meetings"
    keeper = AudioKeeper("Stand-up!", root)
    await run_meeting(keeper)
    files = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert len(files) == 1 and files[0].suffix == ".wav" and files[0].parent == root / "stand-up"


def test_meeting_folder_cannot_escape_the_root(tmp_path):
    folder = meeting_dir(tmp_path, "../../x")
    assert folder.parent == tmp_path.resolve() and folder.name == "x"
    assert meeting_dir(tmp_path, "..").name == "meeting"
    assert len(meeting_dir(tmp_path, "a" * 100).name) == 40


def test_no_secret_or_audio_in_logs(caplog):
    caplog.set_level(logging.DEBUG)
    cap, _ = make("both", FakeSource(fail_start=True), FakeSource(fail_start=True))
    with pytest.raises(CaptureUnavailable):
        cap.start()
    assert "sk-" not in caplog.text and "array" not in caplog.text


def test_to_mono_16k_downmixes_and_resamples():
    stereo = np.stack([np.full(1440, 0.5), np.full(1440, -0.1)], axis=1).astype(np.float32)
    out = to_mono_16k(stereo, 48_000)
    assert out.dtype == np.float32 and out.shape == (480,)
    assert np.allclose(out[5:-5], 0.2, atol=1e-4)
    assert to_mono_16k(np.zeros(1323, dtype=np.float32), 44_100).shape == (480,)


def test_reblocker_gives_exact_frames():
    blocker = Reblocker()
    frames = blocker.add(np.zeros(441, dtype=np.float32)) + blocker.add(np.zeros(441, dtype=np.float32))
    assert len(frames) == 1 and frames[0].shape == (FRAME_SAMPLES,)
