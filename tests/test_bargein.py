"""Barge-in: talking over ARVEX stops it and starts the next turn (#505)."""

import asyncio

import numpy as np
import pytest

from arvex.assistant import SAID_INTERRUPTIONS_OFF, Assistant
from arvex.audio import BargeInDetector, NoiseFloor, SegmenterConfig
from arvex.commands import interruptions_command, is_stop_command
from arvex.wake import WakeWordMatcher

from .fakes import FakeBrain, FakeMic, FakeSynth, FakeTranscriber, RecordingHub
from .test_assistant import FAST_VAD, running, wait_for  # noqa: F401  (running is a fixture)

STORY = "Once upon a time there was a fox. It ran far away. The end."


class HistoryBrain(FakeBrain):
    """Stores each turn once its reply has streamed in full, like the real brain."""

    def __init__(self, reply):
        super().__init__(reply)
        self.history = []

    async def reply(self, text):
        async for delta in super().reply(text):
            yield delta
        self.history += [{"role": "user", "content": text}, {"role": "assistant", "content": self.reply_text}]


async def start_speaking(running, stt_results, barge_in=True, brain=None):  # noqa: F811
    hub, mic = RecordingHub(), FakeMic()
    hub.hold = True
    brain = brain or FakeBrain(STORY)
    assistant = running(Assistant(hub, brain, FakeSynth(), FakeTranscriber(stt_results), mic,
                                  segmenter_config=FAST_VAD, follow_up_seconds=0, barge_in=barge_in))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: hub.state == "speaking")
    return hub, mic, brain, assistant


async def test_talking_over_arvex_stops_it_and_starts_the_next_turn(running):  # noqa: F811
    hub, mic, brain, assistant = await start_speaking(running, ["Tell me a story", "What time is it?"])
    await wait_for(lambda: assistant._mode == "barge")
    mic.tone(0.6, 0.03, syllables=True)  # ARVEX's own voice from the speakers
    mic.say(0.6, silence_after=0.6)  # the user cuts in
    await wait_for(lambda: hub.of_type("stop_audio"))
    await wait_for(lambda: brain.prompts == ["Tell me a story", "What time is it?"])
    assert "listening" in hub.states()[hub.states().index("speaking"):]


async def test_arvex_own_echo_never_cuts_it_off(running):  # noqa: F811
    hub, mic, brain, assistant = await start_speaking(running, ["Tell me a story"])
    await wait_for(lambda: assistant._mode == "barge")
    mic.tone(0.3, 0.12)  # the loud first words of the clip
    mic.tone(3.0, 0.05, syllables=True)
    await wait_for(lambda: mic.queue.empty())
    await asyncio.sleep(0.05)
    assert not hub.of_type("stop_audio")
    assert brain.prompts == ["Tell me a story"]


async def test_a_short_spike_does_not_cut_arvex_off(running):  # noqa: F811
    hub, mic, brain, assistant = await start_speaking(running, ["Tell me a story"])
    await wait_for(lambda: assistant._mode == "barge")
    mic.tone(0.6, 0.02, syllables=True)
    mic.say(0.09, silence_after=0.6)  # a click
    await wait_for(lambda: mic.queue.empty())
    await asyncio.sleep(0.05)
    assert not hub.of_type("stop_audio")


async def test_barge_in_waits_until_the_face_starts_playing_the_clip(running):  # noqa: F811
    hub, mic, brain, assistant = await start_speaking(running, ["Tell me a story", "What time is it?"])
    await wait_for(lambda: assistant._mode == "barge" and hub.of_type("speak"))
    first = hub.of_type("speak")[0]["id"]
    await hub.handle_message({"type": "playing", "id": first})  # this face reports when a clip starts (#764)
    await hub.handle_message({"type": "played", "id": first})
    await wait_for(lambda: len(hub.of_type("speak")) == 2)  # the next clip, still being fetched by the face
    second = hub.of_type("speak")[1]["id"]
    mic.say(0.9, silence_after=0.3)  # the mic before the clip plays is never judged
    await wait_for(lambda: mic.queue.empty())
    await hub.handle_message({"type": "playing", "id": first})  # a late one for the old clip doesn't count
    mic.say(0.9, silence_after=0.3)
    await wait_for(lambda: mic.queue.empty())
    await asyncio.sleep(0.05)
    assert not hub.of_type("stop_audio")
    await hub.handle_message({"type": "playing", "id": second})
    mic.silence(0.7)  # the start of the clip, counted from when it really plays
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: hub.of_type("stop_audio"))


async def test_a_face_that_never_reports_playing_can_still_be_talked_over(running):  # noqa: F811
    hub, mic, brain, assistant = await start_speaking(running, ["Tell me a story", "What time is it?"])
    await wait_for(lambda: assistant._mode == "barge")
    mic.silence(0.7)
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: hub.of_type("stop_audio"))


async def test_saying_stop_over_arvex_stops_without_a_new_turn(running):  # noqa: F811
    hub, mic, brain, assistant = await start_speaking(running, ["Tell me a story", "Stop."])
    await wait_for(lambda: assistant._mode == "barge")
    mic.silence(0.7)  # past the start of the clip, which is never a barge-in
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: hub.of_type("stop_audio"))
    await wait_for(lambda: hub.states()[-1] == "idle" and len(hub.states()) > 4)
    assert brain.prompts == ["Tell me a story"]


async def test_barge_in_off_keeps_the_mic_muted_while_speaking(running):  # noqa: F811
    hub, mic, brain, assistant = await start_speaking(running, ["Tell me a story"], barge_in=False)
    await asyncio.sleep(0.05)
    assert mic.muted and assistant._mode == "off"


async def test_history_keeps_only_the_part_that_was_spoken(running):  # noqa: F811
    brain = HistoryBrain(STORY)
    hub, mic, brain, assistant = await start_speaking(running, ["Tell me a story", "Stop."], brain=brain)
    await wait_for(lambda: brain.history)  # the reply streamed in full; only its first sentence is playing
    await wait_for(lambda: assistant._mode == "barge")
    mic.silence(0.7)  # past the start of the clip, which is never a barge-in
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: hub.of_type("stop_audio"))
    await wait_for(lambda: hub.states()[-1] == "idle" and len(hub.states()) > 4)
    assert brain.history[-1]["content"] == "Once upon a time there was a fox. (cut off by the user)"
    finals = [m["text"] for m in hub.of_type("transcript") if m["role"] == "assistant" and m["final"]]
    assert finals == ["Once upon a time there was a fox."]


async def test_interruptions_can_be_turned_off_by_voice(running):  # noqa: F811
    hub = RecordingHub()
    brain = FakeBrain()
    assistant = running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("Turn interruptions off")
    await wait_for(lambda: not assistant.barge_in)
    await wait_for(lambda: hub.states()[-1] == "idle" and len(hub.states()) > 1)
    assert brain.prompts == []
    final = [m for m in hub.of_type("transcript") if m["role"] == "assistant" and m["final"]]
    assert final[-1]["text"] == SAID_INTERRUPTIONS_OFF


def tone(level):
    return (level * np.sin(np.arange(480) / 3)).astype(np.float32)  # rms is about 0.7 * level


IGNORED = 20  # frames at the start of a clip (0.6 s)


def test_detector_waits_out_the_start_of_each_clip_and_needs_sustained_speech():
    detector = BargeInDetector(NoiseFloor(SegmenterConfig(calibration_seconds=0.0)))
    assert not any(detector.process(tone(0.2)) for _ in range(IGNORED))  # the start of the clip
    detector.reset()
    assert not any(detector.process(tone(0.01)) for _ in range(IGNORED))  # the start of the next reply
    results = [detector.process(tone(0.2)) for _ in range(20)]
    assert True not in results  # as loud as ARVEX's own voice in the last reply: still echo
    detector.start_clip()
    assert not any(detector.process(tone(0.2)) for _ in range(IGNORED))
    results = [detector.process(tone(0.5)) for _ in range(20)]
    assert results.index(True) == 4  # well over the echo for 150 ms, not before


def test_arvex_does_not_cut_itself_off_when_its_voice_gets_louder():
    """Field report: playback starts late and quiet, and the louder words half a second in cut ARVEX off."""
    detector = BargeInDetector(NoiseFloor(SegmenterConfig(calibration_seconds=0.0)))
    start = [tone(0.0)] * 8 + [tone(0.03)] * 6 + [tone(0.06)] * 6  # 240 ms of nothing, then the voice ramps up
    voice = [tone(0.06), tone(0.12), tone(0.08), tone(0.1), tone(0.05)] * 12  # louder words come and go
    assert not any(detector.process(frame) for frame in start + voice)
    assert any(detector.process(tone(0.4)) for _ in range(10))  # the user, close to the mic


def test_detector_voice_check_can_veto():
    detector = BargeInDetector(NoiseFloor(SegmenterConfig(calibration_seconds=0.0)), voice_check=lambda audio: False)
    loud = (0.2 * np.sin(np.arange(480) / 3)).astype(np.float32)
    assert not any(detector.process(loud) for _ in range(40))


def test_stop_and_interruption_phrases():
    assert is_stop_command("Stop.") and is_stop_command("ARVEX, be quiet!")
    assert not is_stop_command("stop the music") and not is_stop_command("")
    assert interruptions_command("Turn interruptions off.") is False
    assert interruptions_command("turn interruptions back on") is True
    assert interruptions_command("what are interruptions?") is None
    assert interruptions_command("turn the lights off") is None


@pytest.mark.parametrize("text", [
    "stop stop", "Stop, stop!", "stop stop stop", "wait wait", "wait wait wait", "quiet quiet",
    "no stop", "No, stop.", "oh stop", "no no stop", "no wait",
    "stop that", "hold on a second", "hold on a sec", "hang on", "hang on a second", "one sec", "one second",
    "ARVEX, stop stop", "no stop please",
])
def test_repeated_or_softened_stop_is_a_stop(text):  # (#1065)
    assert is_stop_command(text)


@pytest.mark.parametrize("text", [
    "stop the music", "stop the timer", "wait for me", "hold on to that file", "no, I said stop the timer",
    "no", "No.", "oh", "no no", "stop stop the music", "stop stop stop stop", "wait wait wait wait", "",
])
def test_stop_lookalikes_are_not_a_stop(text):  # (#1065) a bare "no" still answers ARVEX's yes/no questions
    assert not is_stop_command(text)


def test_detector_bridges_a_dip_between_syllables():
    detector = BargeInDetector(NoiseFloor(SegmenterConfig(calibration_seconds=0.0)))
    loud = (0.2 * np.sin(np.arange(480) / 3)).astype(np.float32)
    quiet = loud * 0.05
    assert not any(detector.process(quiet) for _ in range(IGNORED))  # the start of the clip
    talking = [loud, loud, quiet, loud, loud, loud]  # one soft consonant in the middle
    assert any(detector.process(frame) for frame in talking)


async def start_speaking_with_wake(running, stt_results):  # noqa: F811
    hub, mic = RecordingHub(), FakeMic()
    hub.hold = True
    brain = FakeBrain(STORY)
    assistant = running(Assistant(hub, brain, FakeSynth(), FakeTranscriber(stt_results), mic, wake=WakeWordMatcher(),
                                  segmenter_config=FAST_VAD, follow_up_seconds=0, barge_in=False))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: hub.state == "speaking")
    await wait_for(lambda: assistant._mode == "talk")
    await asyncio.sleep(0.6)  # past the echo guard after unmuting
    return hub, mic, brain, assistant


async def test_barge_in_off_still_stops_on_arvex_stop(running):  # noqa: F811 (#655)
    hub, mic, brain, assistant = await start_speaking_with_wake(running, ["Tell me a story", "Arvex, stop."])
    assert not mic.muted
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: hub.of_type("stop_audio"))
    await wait_for(lambda: hub.states()[-1] == "idle")
    assert brain.prompts == ["Tell me a story"]


async def test_barge_in_off_arvex_with_a_question_starts_the_next_turn(running):  # noqa: F811 (#655)
    hub, mic, brain, assistant = await start_speaking_with_wake(running, ["Tell me a story", "Arvex, what time is it?"])
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: hub.of_type("stop_audio"))
    await wait_for(lambda: brain.prompts == ["Tell me a story", "what time is it"])


async def test_barge_in_off_ignores_other_talk_and_its_own_voice(running):  # noqa: F811 (#655)
    hub, mic, brain, assistant = await start_speaking_with_wake(
        running, ["Tell me a story", "Once upon a time there was a fox.", "Arvex once upon a time there was a fox."])
    mic.say(0.6, silence_after=0.6)  # not the wake word
    mic.say(0.6, silence_after=0.6)  # ARVEX's own sentence, heard with its name in front
    await wait_for(lambda: mic.queue.empty())
    await asyncio.sleep(0.1)
    assert not hub.of_type("stop_audio")
    assert brain.prompts == ["Tell me a story"]


async def test_barge_in_off_ignores_its_own_voice_across_sentences_and_misheard(running):  # noqa: F811 (#655)
    hub, mic, brain, assistant = await start_speaking_with_wake(running, ["Tell me a story"])
    own = assistant.own_voice
    own._sentences = ["Once upon a time there was a fox.", "It ran far away."]
    assert own.text_echo("Arvex there was a fox. It ran far")  # straddles two sentences
    assert own.text_echo("Arvex upon a time there a fox")  # a dropped word
    assert not own.text_echo("Arvex, stop.")
    assert not own.text_echo("Arvex, what time is it?")


async def test_barge_in_off_arvex_alone_stops_and_listens(running):  # noqa: F811 (#655)
    stt = ["Tell me a story", "Arvex.", "What time is it?"]
    hub, mic, brain, assistant = await start_speaking_with_wake(running, stt)
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: hub.of_type("stop_audio"))
    await wait_for(lambda: assistant._mode == "listen")
    await asyncio.sleep(0.6)  # the echo guard after ARVEX stopped talking
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: brain.prompts == ["Tell me a story", "What time is it?"])


def test_arvex_s_first_words_never_cut_it_off_after_a_well_cancelled_reply():
    """The long echo window remembers a quiet, well-cancelled reply; each clip also learns its own (#823)."""
    from arvex.assistant import ECHO_BARGE_CONFIG

    rng = np.random.default_rng(5)
    detector = BargeInDetector(NoiseFloor(), ECHO_BARGE_CONFIG)
    detector.noise.value = 0.0097
    for _ in range(330):  # ten seconds of the last reply, cancelled down to the room's level
        detector._learn_echo(0.0098)
    detector.reset()
    levels = [0.0097] * 10 + [0.06] * 60  # a quiet lead-in, then ARVEX's first words, not yet cancelled
    assert not any(detector.process(rng.standard_normal(480).astype(np.float32) * level) for level in levels)
    # ...while the user talking well over that is still heard
    assert any(detector.process(rng.standard_normal(480).astype(np.float32) * 0.3) for _ in range(20))

