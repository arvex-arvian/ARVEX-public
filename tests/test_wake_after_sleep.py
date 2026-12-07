"""Waking ARVEX after "go to sleep" (#525): a rough "Arvex" is enough, and its own music isn't the room."""

import asyncio

import numpy as np

from arvex.assistant import Assistant
from arvex.audio import NoiseFloor, SegmenterConfig
from arvex.wake import WakeWordMatcher

from .fakes import FakeBrain, FakeMic, FakeSynth, FakeTranscriber, RecordingHub
from .test_assistant import FAST_VAD, running, wait_for  # noqa: F401  (running is a fixture)


def test_matcher_takes_a_looser_threshold_when_asked():
    matcher = WakeWordMatcher()
    assert not matcher.match("Harvey").detected
    assert matcher.match("Harvey", threshold=75).detected
    assert not matcher.match("office", threshold=75).detected


async def asleep(running, heard, monkeypatch):  # noqa: F811
    monkeypatch.setattr("arvex.assistant.UNMUTE_GUARD_SECONDS", 0.0)
    hub, brain, mic = RecordingHub(), FakeBrain(), FakeMic()
    transcriber = FakeTranscriber(heard)
    assistant = running(Assistant(hub, brain, FakeSynth(), transcriber, mic, WakeWordMatcher(), FAST_VAD,
                                  follow_up_seconds=0))
    assistant.ask("go to sleep")
    await wait_for(lambda: hub.states()[-1:] == ["sleeping"])
    return hub, brain, mic, transcriber, assistant


async def test_a_roughly_heard_arvex_wakes_it_while_asleep(running, monkeypatch):  # noqa: F811
    hub, brain, mic, transcriber, assistant = await asleep(running, ["Harvey.", "what time is it"], monkeypatch)
    mic.say(0.5, silence_after=0.5)
    await wait_for(lambda: "listening" in hub.states()[hub.states().index("sleeping"):])
    mic.say(0.8, silence_after=0.5)
    await wait_for(lambda: brain.prompts == ["what time is it"])


async def test_longer_speech_while_asleep_still_needs_the_real_wake_word(running, monkeypatch):  # noqa: F811
    hub, brain, mic, transcriber, assistant = await asleep(running, ["Harvey said we should go now"], monkeypatch)
    mic.say(0.8, silence_after=0.5)
    await wait_for(lambda: len(transcriber.calls) == 1)
    await asyncio.sleep(0.1)
    assert hub.states()[-1] == "sleeping" and brain.prompts == []


async def test_awake_the_usual_wake_word_match_holds(running, monkeypatch):  # noqa: F811
    monkeypatch.setattr("arvex.assistant.UNMUTE_GUARD_SECONDS", 0.0)
    hub, brain, mic = RecordingHub(), FakeBrain(), FakeMic()
    transcriber = FakeTranscriber(["Harvey."])
    running(Assistant(hub, brain, FakeSynth(), transcriber, mic, WakeWordMatcher(), FAST_VAD, follow_up_seconds=0))
    await wait_for(lambda: hub.states() == ["idle"])
    mic.say(0.5, silence_after=0.5)
    await wait_for(lambda: len(transcriber.calls) == 1)
    await asyncio.sleep(0.1)
    assert hub.states() == ["idle"]


async def test_a_second_try_said_during_the_first_check_is_not_dropped(running, monkeypatch):  # noqa: F811
    class Slow(FakeTranscriber):
        async def transcribe(self, audio, hint=""):
            await asyncio.sleep(0.3)  # the first check is still running when the second "Arvex" ends
            return await super().transcribe(audio, hint)

    monkeypatch.setattr("arvex.assistant.UNMUTE_GUARD_SECONDS", 0.0)
    hub, brain, mic = RecordingHub(), FakeBrain(), FakeMic()
    transcriber = Slow(["mumble mumble", "Arvex"])
    assistant = running(Assistant(hub, brain, FakeSynth(), transcriber, mic, WakeWordMatcher(), FAST_VAD,
                                  follow_up_seconds=0))
    assistant.ask("go to sleep")
    await wait_for(lambda: hub.states()[-1:] == ["sleeping"])
    mic.say(0.4, silence_after=0.6)
    mic.say(0.4, silence_after=0.6)
    await wait_for(lambda: "listening" in hub.states()[hub.states().index("sleeping"):])
    assert len(transcriber.calls) == 2


def frames(level, n):
    return [level] * n


def test_a_learned_floor_ignores_arvexs_own_music():
    noise = NoiseFloor(SegmenterConfig(calibration_seconds=0.3))
    for rms in frames(0.004, 40):
        noise.add(rms)
    before = noise.value
    noise.freeze()
    for rms in frames(0.05, 300):  # the opening music in the mic
        noise.add(rms)
    noise.forget(5)
    noise.relearn([0.05] * 50)
    noise.thaw()
    assert noise.value == before


def test_a_floor_learned_over_the_launch_music_starts_over_from_the_room():
    noise = NoiseFloor(SegmenterConfig(calibration_seconds=0.3))
    noise.freeze()  # nothing learned yet: it still learns, so "Arvex" over the music is heard
    for rms in frames(0.05, 40):
        noise.add(rms)
    assert noise.calibrated
    noise.thaw()
    assert not noise.calibrated  # relearns the real room
    for rms in frames(0.004, 40):
        noise.add(rms)
    assert np.isclose(noise.value, 0.004)


def test_a_partly_learned_floor_keeps_its_room_frames_after_the_music():
    noise = NoiseFloor(SegmenterConfig(calibration_seconds=0.6))  # 20 frames to learn
    for rms in frames(0.004, 10):  # half learned when the music starts (a wake just after launch)
        noise.add(rms)
    noise.freeze()
    for rms in frames(0.05, 40):
        noise.add(rms)
    noise.thaw()
    for rms in frames(0.004, 10):  # the other half: calibrated from the room alone
        noise.add(rms)
    assert noise.calibrated and np.isclose(noise.value, 0.004)


async def test_a_queued_try_after_a_wake_is_not_checked_again(running, monkeypatch):  # noqa: F811
    class Slow(FakeTranscriber):
        async def transcribe(self, audio, hint=""):
            await asyncio.sleep(0.3)
            return await super().transcribe(audio, hint)

    monkeypatch.setattr("arvex.assistant.UNMUTE_GUARD_SECONDS", 0.0)
    hub, brain, mic = RecordingHub(), FakeBrain(), FakeMic()
    transcriber = Slow(["Arvex", "Arvex"])
    assistant = running(Assistant(hub, brain, FakeSynth(), transcriber, mic, WakeWordMatcher(), FAST_VAD,
                                  follow_up_seconds=0))
    assistant.ask("go to sleep")
    await wait_for(lambda: hub.states()[-1:] == ["sleeping"])
    mic.say(0.4, silence_after=0.6)
    mic.say(0.4, silence_after=0.6)
    await wait_for(lambda: "listening" in hub.states()[hub.states().index("sleeping"):])
    await asyncio.sleep(0.5)
    assert len([c for c in transcriber.calls if c[1] == "ARVEX"]) == 1


async def test_words_after_a_rough_match_are_never_sent_to_claude(running, monkeypatch):  # noqa: F811
    hub, brain, mic, transcriber, assistant = await asleep(running, ["Harvey, come here."], monkeypatch)
    mic.say(0.5, silence_after=0.5)
    await wait_for(lambda: "listening" in hub.states()[hub.states().index("sleeping"):])
    await asyncio.sleep(0.1)
    assert brain.prompts == []  # it woke to listen; "come here" was not taken as a question
