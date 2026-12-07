"""ARVEX ignores its own voice coming back from the speakers (#252)."""

import asyncio
import logging

import numpy as np
import pytest

import arvex.assistant as module
from arvex import ownvoice
from arvex.assistant import Assistant
from arvex.ownvoice import SELF_PROFILE, OwnVoiceConfig, OwnVoiceFilter
from arvex.voiceid import PROFILE, VoiceIdError
from arvex.wake import WakeWordMatcher

from .fakes import FakeBrain, FakeMic, FakeSynth, FakeTranscriber, RecordingHub
from .test_assistant import FAST_VAD, running, wait_for  # noqa: F401  (running is a fixture)

SENTENCE = "The meeting with the design team starts at three this afternoon."
SECOND_SENTENCE = "I have also moved your dentist appointment to Friday."
SR = 16000


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def speech(seconds=2.0):
    return np.full(int(seconds * SR), 0.1, dtype=np.float32)


class FakeVerifier:
    """Embeds by the sign of the first sample, so a test chooses what a clip 'sounds like'."""

    VOICES = {1.0: (1.0, 0.0, 0.0), 2.0: (0.0, 1.0, 0.0), 3.0: (0.8, 0.6, 0.0), 4.0: (0.0, 0.6, 0.8)}

    def __init__(self, fail=False):
        self.fail = fail
        self.calls = 0

    def embed(self, audio, sr=SR):
        self.calls += 1
        if self.fail:
            raise VoiceIdError("Voice ID needs extra packages")
        return np.array(self.VOICES[round(float(audio[0]))], dtype=np.float32)


def clip(voice, seconds=2.0):
    return np.full(int(seconds * SR), float(voice), dtype=np.float32)


def make_filter(tmp_path, clock=None, verifier=None, **config):
    clock = clock or Clock()
    return OwnVoiceFilter(OwnVoiceConfig(**config), verifier, tmp_path, clock=clock), clock


async def verdict(own, audio, clock, text):
    check = own.begin(audio, clock())
    return None if check is None else await check.verdict(text)


# --- check 1: the transcript ---------------------------------------------------------------------------

async def test_echo_heard_08_seconds_after_playback_ends_is_dropped(tmp_path):
    own, clock = make_filter(tmp_path)
    own.clip_started(SENTENCE)
    clock.now += 4
    own.clip_ended()
    clock.now += 0.8 + 1.0  # the segment started 0.8 s after the clip ended and lasted 1 s
    heard = "The meeting with the design team starts at 3 this afternoon"
    assert await verdict(own, speech(1.0), clock, heard) == "text"


async def test_the_same_echo_heard_2_seconds_after_is_not_filtered(tmp_path):
    own, clock = make_filter(tmp_path)
    own.clip_started(SENTENCE)
    clock.now += 4
    own.clip_ended()
    clock.now += 2.0 + 1.0
    assert await verdict(own, speech(1.0), clock, SENTENCE) is None


async def test_different_words_over_arvex_get_through(tmp_path):
    own, clock = make_filter(tmp_path)
    own.clip_started(SENTENCE)
    clock.now += 2
    assert await verdict(own, speech(1.0), clock, "No wait, cancel that and call my sister") is None
    own.clip_ended()
    clock.now += 0.5
    assert await verdict(own, speech(1.0), clock, "What about tomorrow?") is None


async def test_a_segment_that_ended_before_arvex_spoke_is_not_an_echo(tmp_path):
    own, clock = make_filter(tmp_path)
    heard_at = clock.now
    clock.now += 5
    own.clip_started(SENTENCE)
    assert own.begin(speech(1.0), heard_at) is None


async def test_one_or_two_words_prove_nothing(tmp_path):
    own, clock = make_filter(tmp_path)
    own.clip_started(SENTENCE)
    assert await verdict(own, speech(1.0), clock, "Three this") is None
    assert await verdict(own, speech(1.0), clock, "design") is None


async def test_a_short_reply_does_not_swallow_a_real_command(tmp_path):
    own, clock = make_filter(tmp_path)
    own.clip_started("Okay.")
    assert not own.text_echo("Okay, open Spotify now")


async def test_the_last_two_sentences_are_kept(tmp_path):
    own, clock = make_filter(tmp_path)
    for sentence in (SENTENCE, SECOND_SENTENCE, "Is there anything else you need?"):
        own.clip_started(sentence)
        own.clip_ended()
    assert not own.text_echo(SENTENCE)
    assert own.text_echo(SECOND_SENTENCE)


async def test_window_of_zero_turns_the_gate_off(tmp_path):
    own, clock = make_filter(tmp_path, window_seconds=0)
    own.clip_started(SENTENCE)
    assert own.begin(speech(1.0), clock()) is None


# --- check 2: the voiceprint ---------------------------------------------------------------------------

async def enrolled(tmp_path, verifier=None, key="edge:deep", **config):
    verifier = verifier or FakeVerifier()
    own, clock = make_filter(tmp_path, verifier=verifier, **config)
    own.clip_started(SENTENCE)  # ARVEX is speaking
    synthesized = []

    async def synth(text):
        synthesized.append(text)
        return b"clip"

    return own, clock, verifier, synth, synthesized


@pytest.fixture(autouse=True)
def fake_decoder(monkeypatch):
    monkeypatch.setattr(ownvoice, "decode_audio", lambda data: clip(1.0, 1.0))


async def test_a_segment_that_sounds_like_arvex_is_dropped(tmp_path):
    own, clock, verifier, synth, _ = await enrolled(tmp_path)
    assert await own.enrol_self(synth, "edge:deep")
    assert await verdict(own, clip(1.0), clock, "Some words nobody said") == "voiceprint"


async def test_a_segment_that_sounds_like_someone_else_is_kept(tmp_path):
    own, clock, verifier, synth, _ = await enrolled(tmp_path)
    await own.enrol_self(synth, "edge:deep")
    assert await verdict(own, clip(2.0), clock, "Some words nobody said") is None


async def test_dilshan_scoring_higher_keeps_the_segment(tmp_path):
    own, clock, verifier, synth, _ = await enrolled(tmp_path, arvex_threshold=0.5)
    folder = tmp_path / PROFILE
    folder.mkdir()
    np.save(folder / "embedding.npy", np.array(FakeVerifier.VOICES[3.0], dtype=np.float32))
    await own.enrol_self(synth, "edge:deep")
    # Voice 3 is close to ARVEX's (0.8) and exactly Dilshan's (1.0): his.
    assert await verdict(own, clip(3.0), clock, "Some words nobody said") is None
    # Voice 1 is ARVEX's and only 0.8 like Dilshan's: dropped even with his profile there.
    assert await verdict(own, clip(1.0), clock, "Some words nobody said") == "voiceprint"


async def test_a_short_segment_skips_the_voiceprint(tmp_path):
    own, clock, verifier, synth, _ = await enrolled(tmp_path)
    await own.enrol_self(synth, "edge:deep")
    calls = verifier.calls
    assert await verdict(own, clip(1.0, 0.4), clock, "Some words nobody said") is None
    assert verifier.calls == calls


async def test_outside_the_window_nothing_runs(tmp_path):
    own, clock, verifier, synth, _ = await enrolled(tmp_path)
    await own.enrol_self(synth, "edge:deep")
    own.clip_ended()
    clock.now += 10
    calls = verifier.calls
    assert own.begin(clip(1.0), clock()) is None
    assert verifier.calls == calls


async def test_the_voiceprint_is_rebuilt_only_when_the_voice_changes(tmp_path):
    own, clock, verifier, synth, synthesized = await enrolled(tmp_path)
    await own.enrol_self(synth, "edge:deep")
    built = len(synthesized)
    assert built == len(ownvoice.ENROL_LINES)
    await own.enrol_self(synth, "edge:deep")  # same voice again
    assert len(synthesized) == built
    await own.enrol_self(synth, "edge:clear")  # "change your voice"
    assert len(synthesized) == 2 * built
    again, _ = make_filter(tmp_path, verifier=verifier)  # after a restart the stored one is used
    assert await again.enrol_self(synth, "edge:clear")
    assert len(synthesized) == 2 * built
    assert (tmp_path / SELF_PROFILE / "voice.txt").read_text() == "edge:clear"


async def test_a_voice_change_stops_the_old_voiceprint_at_once(tmp_path):
    own, clock, verifier, synth, _ = await enrolled(tmp_path)
    await own.enrol_self(synth, "edge:deep")
    own.set_voice("edge:clear")  # the new voiceprint isn't built yet
    assert await verdict(own, clip(1.0), clock, "Some words nobody said") is None


async def test_the_cloned_voice_is_never_enrolled_or_checked(tmp_path):
    own, clock, verifier, synth, synthesized = await enrolled(tmp_path)
    assert not await own.enrol_self(synth, "clone:")
    assert synthesized == [] and not (tmp_path / SELF_PROFILE).exists()
    assert await verdict(own, clip(1.0), clock, "Some words nobody said") is None


async def test_a_verifier_that_fails_leaves_the_text_check_working(tmp_path, caplog):
    own, clock, verifier, synth, _ = await enrolled(tmp_path, verifier=FakeVerifier(fail=True))
    with caplog.at_level(logging.DEBUG, logger="arvex.ownvoice"):
        assert not await own.enrol_self(synth, "edge:deep")
        assert not await own.enrol_self(synth, "edge:deep")
    assert len([r for r in caplog.records if r.levelno >= logging.DEBUG]) == 1  # said once
    assert not (tmp_path / SELF_PROFILE).exists()
    assert await verdict(own, clip(1.0), clock, SENTENCE) == "text"


async def test_no_verifier_at_all_is_text_only(tmp_path):
    own, clock = make_filter(tmp_path)
    own.clip_started(SENTENCE)
    assert not own.has_verifier
    assert not await own.enrol_self(FakeSynth().synthesize, "edge:deep")
    assert await verdict(own, clip(1.0), clock, SENTENCE) == "text"


async def test_a_text_to_speech_failure_does_not_raise(tmp_path):
    own, clock, verifier, _, _ = await enrolled(tmp_path)
    assert not await own.enrol_self(FakeSynth(fail=True).synthesize, "edge:deep")


async def test_a_slow_voiceprint_fails_open(tmp_path, monkeypatch):
    own, clock, verifier, synth, _ = await enrolled(tmp_path)
    await own.enrol_self(synth, "edge:deep")
    monkeypatch.setattr(ownvoice, "VOICE_WAIT_SECONDS", 0.01)
    original = own.voice_echo

    def slow(audio):
        import time

        time.sleep(0.3)
        return original(audio)

    own.voice_echo = slow
    assert await verdict(own, clip(1.0), clock, "Some words nobody said") is None


async def test_only_the_arvex_profile_folder_is_written(tmp_path):
    own, clock, verifier, synth, _ = await enrolled(tmp_path)
    await own.enrol_self(synth, "edge:deep")
    files = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file())
    assert files == ["arvex/embedding.npy", "arvex/voice.txt"]  # an embedding, never audio


# --- in the assistant ----------------------------------------------------------------------------------

REPLY = "The meeting with the design team starts at three this afternoon."


def build(running, stt, window=1.5, **kwargs):  # noqa: F811
    hub, mic = RecordingHub(), FakeMic()
    brain = FakeBrain(REPLY)
    assistant = running(Assistant(hub, brain, FakeSynth(), FakeTranscriber(stt), mic, segmenter_config=FAST_VAD,
                                  own_voice=OwnVoiceFilter(OwnVoiceConfig(window_seconds=window)), **kwargs))
    return hub, mic, brain, assistant


async def test_the_tail_of_a_sentence_is_not_taken_as_the_next_command(running, monkeypatch, caplog):  # noqa: F811
    monkeypatch.setattr(module, "UNMUTE_GUARD_SECONDS", 0.0)
    echo = "the design team starts at three this afternoon"
    hub, mic, brain, assistant = build(running, [echo, "And tomorrow?"], follow_up_seconds=3)
    with caplog.at_level(logging.DEBUG):
        assistant.ask("When is the meeting?")
        await wait_for(lambda: hub.state == "listening")
        deadline = assistant._listen_deadline
        mic.say(0.5, silence_after=0.5)  # ARVEX's own voice
        await wait_for(lambda: len(assistant.transcriber.calls) == 1)
        await asyncio.sleep(0.1)
        assert brain.prompts == ["When is the meeting?"]  # no turn from the echo
        assert hub.state == "listening" and assistant._listen_deadline == deadline  # same follow-up timer
        mic.say(0.5, silence_after=0.5)  # then the user, with different words
        await wait_for(lambda: brain.prompts == ["When is the meeting?", "And tomorrow?"])
    assert "ignored ARVEX's own voice (text)" in caplog.text
    assert echo not in caplog.text


async def test_the_follow_up_ends_on_time_after_an_echo(running, monkeypatch):  # noqa: F811
    monkeypatch.setattr(module, "UNMUTE_GUARD_SECONDS", 0.0)
    hub, mic, brain, assistant = build(running, ["the design team starts at three this afternoon"],
                                       follow_up_seconds=0.8)
    assistant.ask("When is the meeting?")
    await wait_for(lambda: hub.state == "listening")
    started = asyncio.get_running_loop().time()
    mic.say(0.5, silence_after=0.5)
    await wait_for(lambda: len(assistant.transcriber.calls) == 1)
    await wait_for(lambda: hub.states()[-1] == "idle")
    assert asyncio.get_running_loop().time() - started < 1.3  # the echo did not restart the 0.8 s
    assert brain.prompts == ["When is the meeting?"]


async def test_the_same_echo_goes_through_with_the_filter_off(running, monkeypatch):  # noqa: F811
    monkeypatch.setattr(module, "UNMUTE_GUARD_SECONDS", 0.0)
    hub, mic, brain, assistant = build(running, ["the design team starts at three this afternoon"], window=0,
                                       follow_up_seconds=3)
    assistant.ask("When is the meeting?")
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.5, silence_after=0.5)
    await wait_for(lambda: len(brain.prompts) == 2)


async def test_barge_in_with_other_words_still_gets_through(running):  # noqa: F811
    hub, mic = RecordingHub(), FakeMic()
    hub.hold = True
    brain = FakeBrain("Once upon a time there was a fox. It ran far away. The end.")
    stt = FakeTranscriber(["Tell me a story", "No, what time is it?"])
    assistant = running(Assistant(hub, brain, FakeSynth(), stt, mic, segmenter_config=FAST_VAD, follow_up_seconds=0))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: assistant._mode == "barge")
    mic.tone(0.6, 0.03, syllables=True)
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: brain.prompts == ["Tell me a story", "No, what time is it?"])


async def test_a_barge_in_that_was_only_an_echo_never_becomes_a_turn(running):  # noqa: F811
    hub, mic = RecordingHub(), FakeMic()
    hub.hold = True
    brain = FakeBrain("Once upon a time there was a fox. It ran far away. The end.")
    stt = FakeTranscriber(["Tell me a story", "once upon a time there was a fox"])
    assistant = running(Assistant(hub, brain, FakeSynth(), stt, mic, segmenter_config=FAST_VAD, follow_up_seconds=0,
                                  listen_timeout=0.4))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: assistant._mode == "barge")
    mic.tone(0.6, 0.03, syllables=True)
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: len(stt.calls) == 2)
    await wait_for(lambda: hub.states()[-1] == "idle")
    assert brain.prompts == ["Tell me a story"]


async def test_an_echo_of_the_wake_word_check_is_ignored_in_any_mode(running, monkeypatch):  # noqa: F811
    monkeypatch.setattr(module, "UNMUTE_GUARD_SECONDS", 0.0)
    hub, mic = RecordingHub(), FakeMic()
    brain = FakeBrain(REPLY)
    stt = FakeTranscriber(["Arvex, the design team starts at three this afternoon", "Arvex, what time is it?"])
    assistant = running(Assistant(hub, brain, FakeSynth(), stt, mic, WakeWordMatcher(), FAST_VAD,
                                  follow_up_seconds=0))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("When is the meeting?")
    await wait_for(lambda: len(brain.prompts) == 1 and hub.states()[-1] == "idle" and len(hub.states()) > 3)
    await wait_for(lambda: assistant._mode == "wake")
    mic.say(0.6, silence_after=0.6)  # ARVEX's tail, heard right after it stopped, with its name in front
    await wait_for(lambda: len(stt.calls) == 1)
    await asyncio.sleep(0.1)
    assert brain.prompts == ["When is the meeting?"]
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: brain.prompts == ["When is the meeting?", "what time is it"])


async def test_changing_the_voice_rebuilds_the_voiceprint_once(running, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ownvoice, "decode_audio", lambda data: clip(1.0, 1.0))
    own = OwnVoiceFilter(OwnVoiceConfig(), FakeVerifier(), tmp_path)

    class Voices(FakeSynth):
        engine = "edge"
        preset = None

        def use(self, engine):
            self.engine = engine
            return True

    synth = Voices()
    hub = RecordingHub()
    assistant = running(Assistant(hub, FakeBrain(), synth, mic=FakeMic(), own_voice=own))
    await wait_for(lambda: (tmp_path / SELF_PROFILE / "voice.txt").exists())
    first = len(synth.texts)
    assert first == len(ownvoice.ENROL_LINES)
    await assistant.control_voice("normal")  # nothing changed
    await asyncio.sleep(0.1)
    assert len(synth.texts) == first
    await assistant.control_voice("own")  # the clone: no voiceprint of it
    await asyncio.sleep(0.1)
    assert len(synth.texts) == first and not own._voice_ready()
