"""A listen turn always ends, even when the mic stops sending frames in the middle of speech (#1398)."""

import asyncio
import logging
import time

import arvex.assistant as module
from arvex.assistant import OFF, Assistant
from arvex.audio import SegmenterConfig

from .fakes import FakeBrain, FakeMic, FakeSynth, FakeTranscriber, RecordingHub
from .test_assistant import running, wait_for  # noqa: F401  (running is a fixture)

# Short limits so a stalled turn ends in about two seconds of real time, not 25.
SHORT = SegmenterConfig(silence_seconds=0.3, calibration_seconds=0.0, max_seconds=1.5)
STALL_WARNING = "microphone stopped sending audio mid-utterance"


def stall_warnings(caplog):
    return [r for r in caplog.records if r.levelno == logging.WARNING and r.getMessage() == STALL_WARNING]


async def test_a_mic_that_stops_mid_speech_ends_the_turn(running, monkeypatch, caplog):  # noqa: F811
    monkeypatch.setattr(module, "LISTEN_STALL_GRACE", 0.2)
    # The fake mic's frames all arrive at once, so the echo guard after unmuting would eat the second turn.
    monkeypatch.setattr(module, "UNMUTE_GUARD_SECONDS", 0.0)
    caplog.set_level(logging.WARNING, logger="arvex")
    hub, mic = RecordingHub(), FakeMic()
    brain = FakeBrain("Here you are.")
    assistant = running(Assistant(hub, brain, FakeSynth(), FakeTranscriber(["Open my mail."]), mic,
                                  segmenter_config=SHORT, listen_timeout=0.3, follow_up_seconds=0))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    mic.tone(0.3, 0.2)  # speech starts, then the headset drops: no more frames, not even silence
    await wait_for(lambda: assistant._listen_segmenter.in_speech)

    # Bound: listen timeout + max_seconds + grace (2 s here); without the fix it never ends.
    await wait_for(lambda: hub.states() == ["idle", "listening", "idle"], timeout=5.0)
    assert assistant._listen_future is None and assistant._mode == OFF
    assert brain.prompts == [] and len(stall_warnings(caplog)) == 1

    # The mic comes back: the next hotkey starts a normal turn.
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: brain.prompts)
    assert brain.prompts == ["Open my mail."] and len(stall_warnings(caplog)) == 1


async def test_hear_reports_the_stall_with_no_words_or_audio(running, monkeypatch):  # noqa: F811
    monkeypatch.setattr(module, "LISTEN_STALL_GRACE", 0.2)
    hub, mic = RecordingHub(), FakeMic()
    assistant = running(Assistant(hub, FakeBrain(), FakeSynth(), FakeTranscriber([]), mic,
                                  segmenter_config=SHORT, listen_timeout=0.3))
    await wait_for(lambda: hub.states() == ["idle"])
    hearing = asyncio.create_task(assistant._hear(0.3, trigger="hotkey"))
    await wait_for(lambda: assistant._listen_future is not None)
    mic.tone(0.3, 0.2)
    heard = await asyncio.wait_for(hearing, 5.0)
    assert heard.text == "" and heard.audio is None and not heard.stopped and heard.reason == "mic stalled"
    assert assistant._listen_future is None and assistant._mode == OFF


async def test_speech_on_a_live_mic_that_runs_past_the_listen_deadline_is_kept(running, monkeypatch):  # noqa: F811
    monkeypatch.setattr(module, "LISTEN_STALL_GRACE", 0.5)
    hub, mic = RecordingHub(), FakeMic()
    brain = FakeBrain("Noted.")
    assistant = running(Assistant(hub, brain, FakeSynth(), FakeTranscriber(["A long thought."]), mic,
                                  segmenter_config=SHORT, listen_timeout=0.3, follow_up_seconds=0))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.15, silence_after=0)
    await wait_for(lambda: assistant._listen_segmenter.in_speech)
    await wait_for(lambda: time.monotonic() > assistant._listen_deadline + 0.1)  # still talking at the deadline
    mic.say(0.2, silence_after=0.6)  # the mic is live: the rest arrives well before the hard limit
    await wait_for(lambda: brain.prompts)
    assert brain.prompts == ["A long thought."]
    assert hub.states()[:3] == ["idle", "listening", "thinking"]
