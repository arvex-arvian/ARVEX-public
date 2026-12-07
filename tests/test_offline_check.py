"""The whole voice path with no internet (#36): the steps with fakes, and the network block itself."""

import io
import socket
import wave

import numpy as np
import pytest

from arvex.offline_check import NetworkBlocked, Step, no_internet, run_checks, verdict, wav_to_float
from arvex.wake import WakeWordMatcher


def wav(seconds=0.5, rate=24000):
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.sin(np.arange(int(seconds * rate)) / 9) * 8000).astype("<i2").tobytes())
    return out.getvalue()


async def speak(text):
    return wav()


def hears(text):
    async def transcribe(audio):
        assert audio.dtype == np.float32 and audio.size == 8000  # resampled to 16 kHz
        return text

    return transcribe


class LocalBrain:
    kind = "local"

    def __init__(self, reply="It's half past ten.", internet=False):
        self.reply, self.internet = reply, internet

    async def complete(self, system, messages, max_tokens=40):
        if self.internet:  # a "local" brain that secretly calls out
            socket.create_connection(("8.8.8.8", 53), timeout=1)
        assert messages[-1]["content"].lower().startswith("what time")
        return self.reply


async def test_every_step_passes_with_a_local_brain():
    steps = await run_checks(speak, hears("Arvex, what time is it?"), WakeWordMatcher().match, LocalBrain())
    assert [s.ok for s in steps] == [True, True, True, True]
    assert verdict(steps) == "The voice path works with no internet."
    assert all(s.line().startswith("PASS") for s in steps)


async def test_no_local_brain_is_a_skip_not_a_fail():
    steps = await run_checks(speak, hears("Arvex what time is it"), WakeWordMatcher().match, None)
    assert [s.ok for s in steps] == [True, True, True, None]
    assert "the brain needs a local model" in verdict(steps)


async def test_a_step_that_reaches_for_the_internet_fails():
    brain = LocalBrain(internet=True)
    steps = await run_checks(speak, hears("Arvex what time is it"), WakeWordMatcher().match, brain)
    assert steps[3].ok is False and "tried the internet" in steps[3].detail


async def test_a_failed_step_skips_the_ones_after_it():
    async def broken(text):
        raise RuntimeError("The backup voice isn't downloaded.")

    steps = await run_checks(broken, hears("x"), WakeWordMatcher().match, LocalBrain())
    assert [s.ok for s in steps] == [False, None, None, None]
    assert "isn't downloaded" in steps[0].detail and "NOT work offline" in verdict(steps)


async def test_a_mishearing_fails_the_wake_word_step():
    steps = await run_checks(speak, hears("hello there"), WakeWordMatcher().match, LocalBrain())
    assert steps[2].ok is False and steps[3].ok is None


def test_the_block_lets_this_pc_through_and_stops_the_rest():
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    with no_internet():
        socket.create_connection(server.getsockname(), timeout=2).close()
        with pytest.raises(NetworkBlocked):
            socket.create_connection(("93.184.216.34", 80), timeout=2)
    server.close()
    assert socket.socket.connect.__name__ == "connect" and "no_internet" not in repr(socket.socket.connect)


def test_wav_at_16k_is_kept_as_is():
    assert wav_to_float(wav(rate=16000)).size == 8000


def test_step_lines():
    assert Step("brain", None, 0.0, "why").line().startswith("SKIP  brain")
