import asyncio
import time

import pytest

from arvex.assistant import MAX_ASK_CHARS, VOICE_FAILED, Assistant, Event, _is_meaningful, describe_error
from arvex.audio import SegmenterConfig
from arvex.commands import WAKE_ALREADY_ON, WAKE_NEVER_BUILT, WAKE_OFF, WAKE_ON
from arvex.screens import SAID_ALL_OFF, SAID_CANT_CLOSE_ALL, ScreenPlan
from arvex.wake import WakeWordMatcher

from .fakes import FakeBrain, FakeMic, FakeSynth, FakeTranscriber, RecordingHub

FAST_VAD = SegmenterConfig(silence_seconds=0.3, calibration_seconds=0.0)  # fakes speak at once


async def wait_for(predicate, timeout=3.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while not predicate():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.01)


@pytest.fixture
async def running():
    tasks = []

    def start(assistant):
        tasks.append(asyncio.create_task(assistant.run()))
        return assistant

    yield start
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


async def test_typed_question_goes_through_think_and_speak(running):
    hub = RecordingHub()
    brain = FakeBrain("Certainly, sir. It is half past nine. Anything else?")
    synth = FakeSynth()
    assistant = running(Assistant(hub, brain, synth, follow_up_seconds=0))

    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("What time is it?")
    await wait_for(lambda: hub.states()[-1:] == ["idle"] and len(hub.states()) > 1)

    assert hub.states() == ["idle", "thinking", "speaking", "idle"]
    assert brain.prompts == ["What time is it?"]
    assert synth.texts == ["Certainly, sir. It is half past nine.", "Anything else?"]
    assert len(hub.of_type("speak")) == 2
    final = [m for m in hub.of_type("transcript") if m["role"] == "assistant" and m["final"]]
    assert final[-1]["text"] == "Certainly, sir. It is half past nine. Anything else?"
    assert hub.of_type("transcript")[0] == {"type": "transcript", "role": "user", "text": "What time is it?",
                                            "final": True}


async def test_hotkey_listens_transcribes_and_answers(running):
    hub, mic = RecordingHub(), FakeMic()
    stt = FakeTranscriber(["What's the weather like?"])
    brain = FakeBrain("I can't check the weather yet, sir.")
    assistant = running(Assistant(hub, brain, FakeSynth(), stt, mic, segmenter_config=FAST_VAD,
                                  follow_up_seconds=0))

    await wait_for(lambda: hub.states() == ["idle"])
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: hub.states()[-1] == "idle" and "speaking" in hub.states())

    assert hub.states() == ["idle", "listening", "thinking", "thinking", "speaking", "idle"]
    assert brain.prompts == ["What's the weather like?"]
    assert hub.of_type("level"), "mic level should be streamed to the face while listening"


async def test_wake_word_with_command_answers_directly(running):
    hub, mic = RecordingHub(), FakeMic()
    stt = FakeTranscriber(["Arvex, tell me a joke."])
    brain = FakeBrain("Why did the robot cross the road?")
    running(Assistant(hub, brain, FakeSynth(), stt, mic, WakeWordMatcher(), FAST_VAD, follow_up_seconds=0))

    await wait_for(lambda: hub.states() == ["idle"])
    mic.say(0.8, silence_after=0.5)
    await wait_for(lambda: brain.prompts)
    assert brain.prompts == ["tell me a joke"]
    assert stt.calls[0][1] == "ARVEX"  # wake checks bias Whisper toward the name


async def test_wake_word_alone_starts_listening(running):
    hub, mic = RecordingHub(), FakeMic()
    stt = FakeTranscriber(["Arvex.", "Open the pod bay doors."])
    brain = FakeBrain("I'm afraid I can't do that.")
    running(Assistant(hub, brain, FakeSynth(), stt, mic, WakeWordMatcher(), FAST_VAD, follow_up_seconds=0))

    await wait_for(lambda: hub.states() == ["idle"])
    mic.say(0.5, silence_after=0.5)
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.8, silence_after=0.5)
    await wait_for(lambda: brain.prompts)
    assert brain.prompts == ["Open the pod bay doors."]


async def test_other_speech_does_not_wake(running):
    hub, mic = RecordingHub(), FakeMic()
    stt = FakeTranscriber(["I was just talking to my friend."])
    brain = FakeBrain()
    running(Assistant(hub, brain, FakeSynth(), stt, mic, WakeWordMatcher(), FAST_VAD))

    await wait_for(lambda: hub.states() == ["idle"])
    mic.say(0.8, silence_after=0.5)
    await wait_for(lambda: stt.calls)
    await asyncio.sleep(0.1)
    assert brain.prompts == [] and hub.states() == ["idle"]


async def test_follow_up_listens_again_without_wake_word(running, monkeypatch):
    import arvex.assistant as module

    # Since barge-in, the guard also follows speaking (the mic was open for cut-ins), and the
    # fake mic's frames all arrive at once, so they would all fall inside it.
    monkeypatch.setattr(module, "UNMUTE_GUARD_SECONDS", 0.0)
    hub, mic = RecordingHub(), FakeMic()
    stt = FakeTranscriber(["And tomorrow?"])
    brain = FakeBrain("Sunny.")
    assistant = running(Assistant(hub, brain, FakeSynth(), stt, mic, segmenter_config=FAST_VAD,
                                  follow_up_seconds=2))

    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("Weather today?")
    await wait_for(lambda: hub.state == "listening")
    assert hub.sent[-1]["detail"] == "follow-up"
    mic.say(0.5, silence_after=0.5)
    await wait_for(lambda: len(brain.prompts) == 2)
    assert brain.prompts == ["Weather today?", "And tomorrow?"]


async def test_a_phone_turn_opens_no_follow_up_on_the_pc_mic(running, monkeypatch):
    import arvex.assistant as module

    monkeypatch.setattr(module, "UNMUTE_GUARD_SECONDS", 0.0)
    hub, mic = RecordingHub(), FakeMic()
    stt = FakeTranscriber(["And tomorrow?"])
    brain = FakeBrain("Sunny.")
    assistant = running(Assistant(hub, brain, FakeSynth(), stt, mic, segmenter_config=FAST_VAD,
                                  follow_up_seconds=2))

    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("Weather today?", trigger="remote")  # /api/voice: the phone does its own follow-up (#1970)
    await wait_for(lambda: hub.states()[-1] == "idle" and len(hub.states()) > 2)
    mic.say(0.5, silence_after=0.5)  # no wake word, so the PC mic must not take this as the next turn
    await asyncio.sleep(0.5)
    assert brain.prompts == ["Weather today?"]
    assert not any(m.get("detail") == "follow-up" for m in hub.sent if m.get("type") == "state")


async def test_silence_after_trigger_returns_to_idle(running):
    hub, mic = RecordingHub(), FakeMic()
    assistant = running(Assistant(hub, FakeBrain(), FakeSynth(), FakeTranscriber([]), mic,
                                  segmenter_config=FAST_VAD, listen_timeout=0.3))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.trigger()
    mic.silence(1.0)
    await wait_for(lambda: hub.states() == ["idle", "listening", "idle"])


async def test_typing_while_listening_is_used_as_the_question(running):
    hub, mic = RecordingHub(), FakeMic()
    brain = FakeBrain("Done.")
    assistant = running(Assistant(hub, brain, FakeSynth(), FakeTranscriber([]), mic,
                                  segmenter_config=FAST_VAD, follow_up_seconds=0))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    assistant.ask("typed instead")
    await wait_for(lambda: brain.prompts)
    assert brain.prompts == ["typed instead"]


async def test_trigger_interrupts_speech(running):
    hub = RecordingHub()
    brain = FakeBrain("This is a very long answer that keeps going and going for quite a while indeed.",
                      delay=0.05)
    assistant = running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("Tell me everything")
    await wait_for(lambda: hub.state == "thinking")
    assistant.stop()
    await wait_for(lambda: hub.of_type("stop_audio"))
    await wait_for(lambda: hub.states()[-1] == "idle" and len(hub.states()) > 2)


async def test_ui_messages_are_routed(running):
    hub = RecordingHub()
    brain = FakeBrain("Hello.")
    running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0))
    await wait_for(lambda: hub.states() == ["idle"])
    await hub.handle_message({"type": "ask", "text": "Hi there"})
    await wait_for(lambda: brain.prompts == ["Hi there"])
    await hub.handle_message({"type": "reset"})
    assert brain.resets == 1


async def test_brain_error_is_shown_and_spoken(running):
    import anthropic

    hub = RecordingHub()
    error = anthropic.APIConnectionError.__new__(anthropic.APIConnectionError)
    synth = FakeSynth()
    assistant = running(Assistant(hub, FakeBrain(error=error), synth, follow_up_seconds=0))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("Hello?")
    await wait_for(lambda: synth.texts)
    assert "can't reach my servers" in synth.texts[0]
    assert hub.of_type("error")


async def test_tts_failure_still_shows_text(running):
    hub = RecordingHub()
    assistant = running(Assistant(hub, FakeBrain("Hello there, sir."), FakeSynth(fail=True), follow_up_seconds=0))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("Hi")
    await wait_for(lambda: any(m["role"] == "assistant" and m["final"] for m in hub.of_type("transcript")))
    assert [m["message"] for m in hub.of_type("error")] == [VOICE_FAILED]


async def test_tts_failure_warns_once_per_reply(running, monkeypatch):
    monkeypatch.setattr("arvex.assistant.TTS_RETRY_SECONDS", 0)
    hub = RecordingHub()
    brain = FakeBrain("Hello there, sir. It is a fine day. Anything else?")
    assistant = running(Assistant(hub, brain, FakeSynth(fail=True), follow_up_seconds=0))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("Hi")
    await wait_for(lambda: any(m["role"] == "assistant" and m["final"] for m in hub.of_type("transcript")))
    assert len(hub.of_type("error")) == 1


async def test_a_failed_voice_is_not_tried_again_in_the_same_reply(running, monkeypatch):
    monkeypatch.setattr("arvex.assistant.TTS_RETRY_SECONDS", 0)
    hub, synth = RecordingHub(), FakeSynth(fail=True)
    brain = FakeBrain("One. Two. Three. Four. Five.")
    assistant = running(Assistant(hub, brain, synth, follow_up_seconds=0))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("Count")
    await wait_for(lambda: any(m["role"] == "assistant" and m["final"] for m in hub.of_type("transcript")))
    assert len(synth.texts) < 10  # not two tries for each of the five sentences


async def test_a_hung_voice_times_out(running, monkeypatch):
    monkeypatch.setattr("arvex.assistant.TTS_RETRY_SECONDS", 0)
    monkeypatch.setattr("arvex.assistant.TTS_TIMEOUT", 0.05)

    class HungSynth(FakeSynth):
        async def synthesize(self, text):
            self.texts.append(text)
            await asyncio.sleep(10)

    hub, synth = RecordingHub(), HungSynth()
    assistant = running(Assistant(hub, FakeBrain("Hello there, sir."), synth, follow_up_seconds=0))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("Hi")
    await wait_for(lambda: any(m["role"] == "assistant" and m["final"] for m in hub.of_type("transcript")))
    assert synth.texts == ["Hello there, sir."] * 2
    assert [m["message"] for m in hub.of_type("error")] == [VOICE_FAILED]


async def test_tts_is_retried_once_after_a_dropped_connection(running, monkeypatch):
    monkeypatch.setattr("arvex.assistant.TTS_RETRY_SECONDS", 0)
    hub, synth = RecordingHub(), FakeSynth(fail_times=1)
    assistant = running(Assistant(hub, FakeBrain("Hello there, sir."), synth, follow_up_seconds=0))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("Hi")
    await wait_for(lambda: hub.states()[-1] == "idle" and "speaking" in hub.states())
    assert synth.texts == ["Hello there, sir.", "Hello there, sir."]
    assert hub.of_type("speak") and not hub.of_type("error")


async def test_without_mic_listening_explains_how_to_type(running):
    hub = RecordingHub()
    assistant = running(Assistant(hub, FakeBrain(), FakeSynth()))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.trigger()
    await wait_for(lambda: hub.of_type("error"))
    assert "Type" in hub.of_type("error")[0]["message"]


def test_meaningful_filter():
    assert _is_meaningful("What's the time?")
    assert not _is_meaningful("")
    assert not _is_meaningful(" Thank you. ")
    assert not _is_meaningful("...")


def test_describe_error_fallback():
    assert "went wrong" in describe_error(ValueError("x"))


async def test_code_blocks_are_not_spoken(running):
    hub, synth = RecordingHub(), FakeSynth()
    brain = FakeBrain("Here you go, sir. ```python\nx = 1. y = 2\n``` That is all for now.")
    assistant = running(Assistant(hub, brain, synth, follow_up_seconds=0))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("Show me some code")
    await wait_for(lambda: hub.states()[-1:] == ["idle"] and len(hub.states()) > 1)
    spoken = " ".join(synth.texts)
    assert "`" not in spoken and "x = 1" not in spoken
    assert "That is all for now." in spoken


async def test_long_typed_question_is_capped(running):
    hub, brain = RecordingHub(), FakeBrain("Noted.")
    assistant = running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("a" * (MAX_ASK_CHARS + 500))
    await wait_for(lambda: brain.prompts)
    assert len(brain.prompts[0]) == MAX_ASK_CHARS


class BrokenTranscriber(FakeTranscriber):
    async def transcribe(self, audio, hint=""):
        self.calls.append((len(audio), hint))
        raise RuntimeError("model missing")


class SlowTranscriber(FakeTranscriber):
    async def transcribe(self, audio, hint=""):
        self.calls.append((len(audio), hint))
        await asyncio.sleep(10)
        return "too late"


async def test_speech_to_text_failure_is_shown_and_the_loop_keeps_running(running):
    hub, mic = RecordingHub(), FakeMic()
    brain = FakeBrain("Still here, sir.")
    assistant = running(Assistant(hub, brain, FakeSynth(), BrokenTranscriber([]), mic, segmenter_config=FAST_VAD,
                                  follow_up_seconds=0))

    await wait_for(lambda: hub.states() == ["idle"])
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: hub.of_type("error") and hub.state == "idle")
    assert "make out" in hub.of_type("error")[0]["message"]

    assistant.ask("Are you there?")
    await wait_for(lambda: brain.prompts == ["Are you there?"] and hub.state == "idle")


async def test_unexpected_error_in_a_turn_does_not_stop_the_loop(running):
    hub = RecordingHub()
    brain = FakeBrain("Fine.")
    assistant = running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0))
    calls = []

    async def broken_set_state(state, detail=""):
        calls.append(state)
        if state == "thinking" and len(calls) == 2:
            raise RuntimeError("face went away")
        return await type(hub).set_state(hub, state, detail)

    hub.set_state = broken_set_state
    await wait_for(lambda: calls == ["idle"])
    assistant.ask("First")
    await wait_for(lambda: hub.of_type("error"))
    assistant.ask("Second")
    await wait_for(lambda: brain.prompts[-1:] == ["Second"] and hub.state == "idle")


async def test_stop_while_transcribing_returns_to_idle(running):
    hub, mic = RecordingHub(), FakeMic()
    brain = FakeBrain("Unused.")
    assistant = running(Assistant(hub, brain, FakeSynth(), SlowTranscriber([]), mic, segmenter_config=FAST_VAD,
                                  follow_up_seconds=0))

    await wait_for(lambda: hub.states() == ["idle"])
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: hub.state == "thinking")
    assistant.stop()
    await wait_for(lambda: hub.state == "idle")
    assert brain.prompts == []
    assert assistant.events.empty(), "the stop must be used up, not queued again"


async def test_mic_failure_is_reported_and_retried(running, monkeypatch):
    monkeypatch.setattr("arvex.assistant.MIC_RETRY_SECONDS", 0.01)
    hub, mic = RecordingHub(), FakeMic()
    reads = []
    original = mic.read

    async def flaky_read():
        reads.append(1)
        if len(reads) <= 3:
            raise OSError("device unplugged")
        return await original()

    mic.read = flaky_read
    running(Assistant(hub, FakeBrain(), FakeSynth(), FakeTranscriber([]), mic, WakeWordMatcher(), FAST_VAD))
    await wait_for(lambda: len(reads) > 3)
    errors = hub.of_type("error")
    assert len(errors) == 1 and "microphone" in errors[0]["message"]


async def test_error_text_is_not_part_of_the_answer(running):
    import anthropic

    error = anthropic.APIConnectionError.__new__(anthropic.APIConnectionError)

    class HalfBrain(FakeBrain):
        async def reply(self, text):
            self.prompts.append(text)
            yield "The capital of France is Paris. "
            raise error

    hub, synth = RecordingHub(), FakeSynth()
    assistant = running(Assistant(hub, HalfBrain(), synth, follow_up_seconds=0))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("Capital of France?")
    await wait_for(lambda: hub.of_type("error") and hub.state == "idle")

    final = [m for m in hub.of_type("transcript") if m["role"] == "assistant" and m["final"]]
    assert final[-1]["text"] == "The capital of France is Paris."
    assert len(synth.texts) == 2, "the error is still spoken"


async def test_stale_trigger_does_not_cut_off_the_reply(running):
    hub, synth = RecordingHub(), FakeSynth()
    reply = "Certainly, sir. It is half past nine. Anything else?"
    assistant = running(Assistant(hub, FakeBrain(reply), synth, follow_up_seconds=0))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("Count")
    assistant.trigger()  # e.g. the hotkey pressed together with the wake word
    await wait_for(lambda: hub.states()[-1:] == ["idle"] and "speaking" in hub.states())
    assert synth.texts == ["Certainly, sir. It is half past nine.", "Anything else?"]
    assert hub.states() == ["idle", "thinking", "speaking", "idle"]


async def test_voice_is_synthesised_only_a_few_sentences_ahead(running):
    from arvex.assistant import TTS_PREFETCH

    hub = RecordingHub()
    started = []
    release = asyncio.Event()

    class GatedSynth(FakeSynth):
        async def synthesize(self, text):
            started.append(text)
            await release.wait()
            return await super().synthesize(text)

    reply = " ".join(f"This is sentence number {n} of my reply." for n in range(8))
    assistant = running(Assistant(hub, FakeBrain(reply), GatedSynth(), follow_up_seconds=0))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("Talk")
    await wait_for(lambda: len(started) == TTS_PREFETCH)
    await asyncio.sleep(0.05)
    assert len(started) == TTS_PREFETCH
    release.set()
    await wait_for(lambda: len(started) == 8 and hub.state == "idle")


async def test_hung_wake_check_does_not_disable_the_wake_word(running, monkeypatch):
    monkeypatch.setattr("arvex.assistant.TRANSCRIBE_TIMEOUT", 0.05)
    hub, mic = RecordingHub(), FakeMic()
    stt = SlowTranscriber([])
    assistant = running(Assistant(hub, FakeBrain(), FakeSynth(), stt, mic, WakeWordMatcher(), FAST_VAD))
    await wait_for(lambda: hub.states() == ["idle"])
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: len(stt.calls) == 1)
    await wait_for(lambda: not assistant._wake_busy)


async def test_cancel_helper_never_swallows_the_callers_cancellation():
    from arvex.assistant import _cancel

    async def slow_to_stop():
        try:
            await asyncio.sleep(10)
        finally:
            await asyncio.sleep(0.2)  # cleanup takes a while

    async def caller():
        child = asyncio.create_task(slow_to_stop())
        await asyncio.sleep(0)  # let the child start
        await _cancel(child)
        return "carried on"

    outer = asyncio.create_task(caller())
    await asyncio.sleep(0.05)
    outer.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(outer, 1.0)


async def test_assistant_stops_promptly_when_cancelled_mid_turn():
    for delay in (0.0, 0.01, 0.03, 0.06, 0.1):
        hub, mic = RecordingHub(), FakeMic()
        assistant = Assistant(hub, FakeBrain("Certainly, sir. It is half past nine.", delay=0.01), FakeSynth(),
                              SlowTranscriber([]), mic, segmenter_config=FAST_VAD, follow_up_seconds=0)
        task = asyncio.create_task(assistant.run())
        await wait_for(lambda h=hub: h.states() == ["idle"])
        assistant.ask("Time?")
        await asyncio.sleep(delay)
        task.cancel()
        done, _ = await asyncio.wait({task}, timeout=1.0)
        assert task in done, f"run() kept going after cancel (delay {delay})"


async def test_mic_ignores_the_echo_right_after_arvex_speaks(running, monkeypatch):
    import arvex.assistant as module

    monkeypatch.setattr(module, "UNMUTE_GUARD_SECONDS", 2.0)
    hub, mic, brain = RecordingHub(), FakeMic(), FakeBrain("Half past nine, sir.")
    stt = FakeTranscriber(["What's the time?", "Thanks."])
    assistant = running(Assistant(hub, brain, FakeSynth(), stt, mic,
                                  segmenter_config=FAST_VAD, follow_up_seconds=2.0))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: "speaking" in hub.states() and hub.state == "listening")  # the follow-up listen
    mic.say(0.4, silence_after=0.4)  # the speakers' tail of ARVEX's own voice, heard at once
    await wait_for(lambda: hub.states()[-1] == "idle", timeout=5.0)
    assert brain.prompts == ["What's the time?"]  # the echo was not taken as a follow-up


async def test_each_spoken_turn_logs_its_timing(running, caplog):
    import logging

    caplog.set_level(logging.INFO, logger="arvex.assistant")
    hub, mic = RecordingHub(), FakeMic()
    stt = FakeTranscriber(["What's the weather like?"])
    running(Assistant(hub, FakeBrain("Warm and sunny, sir."), FakeSynth(), stt, mic,
                      segmenter_config=FAST_VAD, follow_up_seconds=0)).trigger()
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: "Turn timing" in caplog.text)
    assert "the end of your pause" in caplog.text and ", reply " in caplog.text
    line = next(r.getMessage() for r in caplog.records if "Turn timing" in r.getMessage())
    from arvex.skills.reply_speed import parse_line

    turn = parse_line(f"2026-10-27 09:00:00,000 INFO  arvex.assistant: {line}")  # the speed skill reads it back
    assert turn is not None and turn.reply is not None


async def test_face_command_switches_the_face_without_asking_claude(running):
    hub = RecordingHub()
    brain = FakeBrain()
    synth = FakeSynth()
    assistant = running(Assistant(hub, brain, synth, follow_up_seconds=0))

    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("Switch to the hologram face")
    await wait_for(lambda: hub.states()[-1:] == ["idle"] and len(hub.states()) > 1)

    assert brain.prompts == []
    assert hub.of_type("face") == [{"type": "face", "face": "hologram"}]
    assert synth.texts == ["Switching to the hologram face."]


async def test_wake_word_off_on_off_by_voice(running):
    hub, mic = RecordingHub(), FakeMic()
    stt = FakeTranscriber(["Arvex, go quiet.", "Listen for your name again.", "Go quiet."])
    brain, synth = FakeBrain(), FakeSynth()
    assistant = running(Assistant(hub, brain, synth, stt, mic, WakeWordMatcher(), FAST_VAD, follow_up_seconds=0))

    await wait_for(lambda: hub.states() == ["idle"])
    mic.say(0.8, silence_after=0.5)
    await wait_for(lambda: " ".join(synth.texts) == WAKE_OFF)
    await wait_for(lambda: hub.states()[-1] == "idle" and "speaking" in hub.states())
    await asyncio.sleep(0.6)  # past the guard after ARVEX's own voice
    assert assistant._mode == "off" and not assistant._wake_on

    # Speech in the room is not transcribed while the wake word is off.
    calls = len(stt.calls)
    mic.say(0.8, silence_after=0.5)
    await wait_for(mic.queue.empty)
    await asyncio.sleep(0.1)
    assert len(stt.calls) == calls

    assistant.trigger()  # the hotkey still works
    await wait_for(lambda: hub.state == "listening")
    await asyncio.sleep(0.6)  # past the guard after the mic was muted
    mic.say(0.8, silence_after=0.5)
    await wait_for(lambda: " ".join(synth.texts).endswith(WAKE_ON))
    await wait_for(lambda: hub.states()[-1] == "idle" and assistant._mode == "wake")
    assert assistant._wake_on

    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    await asyncio.sleep(0.6)
    mic.say(0.8, silence_after=0.5)
    await wait_for(lambda: " ".join(synth.texts).endswith(WAKE_OFF))
    await wait_for(lambda: assistant._mode == "off")
    assert brain.prompts == []


async def test_wake_word_cannot_be_turned_on_when_never_built(running):
    hub, mic = RecordingHub(), FakeMic()
    stt = FakeTranscriber(["Listen for your name again."])
    synth = FakeSynth()
    assistant = running(Assistant(hub, FakeBrain(), synth, stt, mic, segmenter_config=FAST_VAD, follow_up_seconds=0))

    await wait_for(lambda: hub.states() == ["idle"])
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.8, silence_after=0.5)
    await wait_for(lambda: " ".join(synth.texts) == WAKE_NEVER_BUILT)
    assert not assistant._wake_on and assistant.wake is None


async def test_wake_word_already_on_changes_nothing(running):
    hub, synth = RecordingHub(), FakeSynth()
    assistant = running(Assistant(hub, FakeBrain(), synth, wake=WakeWordMatcher(), follow_up_seconds=0))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("Start listening for your name")
    await wait_for(lambda: synth.texts == [WAKE_ALREADY_ON])
    assert assistant._wake_on


async def test_notes_source_command_sets_the_next_meeting_without_asking_claude(running):
    from arvex.notes.messages import SOURCE_REPLIES

    hub, brain, synth = RecordingHub(), FakeBrain(), FakeSynth()
    assistant = running(Assistant(hub, brain, synth, follow_up_seconds=0))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("Take notes from PC sound only")
    await wait_for(lambda: synth.texts == [SOURCE_REPLIES["pc"]])
    assert assistant.notes_source == "pc" and brain.prompts == []


async def test_notes_source_cannot_change_during_a_meeting(running):
    from arvex.notes.messages import SOURCE_BUSY

    hub, synth = RecordingHub(), FakeSynth()
    assistant = running(Assistant(hub, FakeBrain(), synth, follow_up_seconds=0, notes_source="both"))
    assistant.notes_running = lambda: True
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("Take notes from my mic only")
    await wait_for(lambda: " ".join(synth.texts) == SOURCE_BUSY)  # spoken a sentence at a time
    assert assistant.notes_source == "both"


async def test_chat_notes_command_is_answered_without_asking_claude(running):
    hub = RecordingHub()
    brain = FakeBrain()

    async def handle(action):
        return f"handled {action}."

    brain.handle_summary_command = handle
    synth = FakeSynth()
    assistant = running(Assistant(hub, brain, synth, follow_up_seconds=0))

    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("Stop keeping notes")
    await wait_for(lambda: hub.states()[-1:] == ["idle"] and len(hub.states()) > 1)

    assert brain.prompts == []
    assert synth.texts == ["handled off."]


def make_opening(tmp_path, setting="abyss"):
    """A real OpeningSound over tiny stand-in files, so a played clip shows which sound it was."""
    from arvex.opening import SOUND_FILES, OpeningSound

    for name, file in SOUND_FILES.items():
        (tmp_path / file).write_bytes(f"mp3:{name}".encode())
    return OpeningSound(tmp_path, setting)


def clips(hub):
    return [hub.clips_played[m["id"]] for m in hub.of_type("speak")]


def record_clips(hub):
    hub.clips_played = {}
    original = hub.broadcast

    async def broadcast(message):
        if message["type"] == "speak":
            hub.clips_played[message["id"]] = hub.clips.get(message["id"])
        await original(message)

    hub.broadcast = broadcast
    return hub


async def test_opening_music_plays_once_at_launch(running, tmp_path):
    hub = record_clips(RecordingHub())
    assistant = running(Assistant(hub, FakeBrain("Half past nine."), FakeSynth(), follow_up_seconds=0,
                                  opening=make_opening(tmp_path)))

    await wait_for(lambda: len(hub.of_type("speak")) == 1)
    assert clips(hub) == [b"mp3:abyss"]
    assistant.ask("What time is it?")
    await wait_for(lambda: hub.states()[-1:] == ["idle"] and len(hub.of_type("speak")) == 2)
    await asyncio.sleep(0.05)
    assert clips(hub).count(b"mp3:abyss") == 1  # not again for an ordinary turn


async def test_opening_music_waits_for_the_face_and_gives_up_without_one(running, monkeypatch, tmp_path):
    monkeypatch.setattr("arvex.assistant.OPENING_WAIT_SECONDS", 0.05)
    hub = RecordingHub()
    hub.clients.clear()  # no face open
    synth = FakeSynth()
    assistant = running(Assistant(hub, FakeBrain(), synth, follow_up_seconds=0, opening=make_opening(tmp_path)))

    await wait_for(lambda: hub.states().count("idle") >= 2)  # launch went on to the main loop
    assert hub.of_type("speak") == []
    hub.clients.add(object())
    assistant.ask("Hello")
    await wait_for(lambda: synth.texts != [])


async def test_a_broken_opening_never_stops_arvex(running, tmp_path, monkeypatch):
    opening = make_opening(tmp_path)

    async def broken():
        raise RuntimeError("decoder exploded")

    monkeypatch.setattr(opening, "audio", broken)
    hub = RecordingHub()
    synth = FakeSynth()
    assistant = running(Assistant(hub, FakeBrain(), synth, follow_up_seconds=0, opening=opening))
    assistant.ask("Hello")
    await wait_for(lambda: synth.texts != [])


async def test_off_plays_nothing_at_launch(running, tmp_path):
    hub = record_clips(RecordingHub())
    assistant = running(Assistant(hub, FakeBrain("Hi."), FakeSynth(), follow_up_seconds=0,
                                  opening=make_opening(tmp_path, "off")))
    assistant.ask("Hello")
    await wait_for(lambda: len(hub.of_type("speak")) == 1)
    assert hub.of_type("speak")[0]["text"] == "Hi."  # only the reply, no music


async def test_change_opening_music_switches_and_plays_the_new_one(running, tmp_path):
    hub = record_clips(RecordingHub())
    brain = FakeBrain()
    synth = FakeSynth()
    assistant = running(Assistant(hub, brain, synth, follow_up_seconds=0, opening=make_opening(tmp_path)))
    await wait_for(lambda: len(hub.of_type("speak")) == 1)  # the launch music

    assistant.ask("OK Arvex, change opening music")
    await wait_for(lambda: len(hub.of_type("speak")) == 3)

    assert brain.prompts == []
    assert synth.texts == ["Opening music changed to Collapse."]
    assert clips(hub)[-1] == b"mp3:collapse"  # the preview, after the spoken reply


async def test_turning_opening_music_off_plays_no_preview(running, tmp_path):
    hub = RecordingHub()
    synth = FakeSynth()
    assistant = running(Assistant(hub, FakeBrain(), synth, follow_up_seconds=0, opening=make_opening(tmp_path)))
    await wait_for(lambda: len(hub.of_type("speak")) == 1)

    assistant.ask("turn off the opening music")
    await wait_for(lambda: hub.states()[-1:] == ["idle"] and synth.texts != [])
    await asyncio.sleep(0.05)
    assert synth.texts == ["Opening music is off."]
    assert len(hub.of_type("speak")) == 2


async def test_without_opening_music_the_command_goes_to_claude(running):
    hub = RecordingHub()
    brain = FakeBrain()
    assistant = running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0))
    assistant.ask("change opening music")
    await wait_for(lambda: brain.prompts == ["change opening music"])


async def test_go_to_sleep_dims_and_only_the_wake_word_wakes_it(running, tmp_path, monkeypatch):
    from arvex.assistant import SAID_SLEEP

    monkeypatch.setattr("arvex.assistant.UNMUTE_GUARD_SECONDS", 0.0)

    hub = record_clips(RecordingHub())
    brain = FakeBrain("It is nine.")
    synth = FakeSynth()
    mic = FakeMic()
    transcriber = FakeTranscriber(["what's the weather like", "Arvex", "what time is it"])
    assistant = running(Assistant(hub, brain, synth, transcriber, mic, WakeWordMatcher(), FAST_VAD,
                                  follow_up_seconds=0, opening=make_opening(tmp_path)))
    await wait_for(lambda: len(hub.of_type("speak")) == 1)  # launch music

    assistant.ask("OK Arvex, go to sleep")
    await wait_for(lambda: hub.states()[-1:] == ["sleeping"])
    assert synth.texts == [SAID_SLEEP] and brain.prompts == []

    mic.say(0.8, silence_after=0.5)  # ordinary speech while asleep: transcribed for the wake word, never answered
    await wait_for(lambda: len(transcriber.calls) == 1)
    await asyncio.sleep(0.1)
    assert hub.states()[-1] == "sleeping" and brain.prompts == []

    mic.say(0.5, silence_after=0.5)  # "Arvex": wakes and listens straight away, with no music to wait through
    await wait_for(lambda: "listening" in hub.states()[hub.states().index("sleeping"):])
    assert clips(hub).count(b"mp3:abyss") == 1  # only the launch music
    assert {"type": "state", "state": "idle", "detail": "waking"} in hub.sent
    mic.say(0.8, silence_after=0.5)
    await wait_for(lambda: brain.prompts == ["what time is it"])


async def test_wake_word_with_a_command_wakes_and_answers_it(running, tmp_path):
    hub = RecordingHub()
    brain = FakeBrain("It is nine.")
    assistant = running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0, opening=make_opening(tmp_path, "off")))
    assistant.ask("go to sleep")
    await wait_for(lambda: hub.states()[-1:] == ["sleeping"])
    assistant.events.put_nowait(Event("wake", "what time is it"))
    await wait_for(lambda: brain.prompts == ["what time is it"])


async def test_wake_up_words_just_wake_it(running):
    hub = RecordingHub()
    brain = FakeBrain()
    assistant = running(Assistant(hub, brain, FakeSynth(), FakeTranscriber([]), FakeMic(), follow_up_seconds=0))
    assistant.ask("go to sleep")
    await wait_for(lambda: hub.states()[-1:] == ["sleeping"])
    assistant.events.put_nowait(Event("wake", "wake up"))
    await wait_for(lambda: hub.states()[-1:] == ["listening"])
    assert brain.prompts == []


async def test_stop_does_not_wake_it_but_the_hotkey_and_typing_do(running):
    hub = RecordingHub()
    brain = FakeBrain()
    assistant = running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0))
    assistant.ask("goodnight")
    await wait_for(lambda: hub.states()[-1:] == ["sleeping"])
    assistant.stop()
    await asyncio.sleep(0.05)
    assert hub.states()[-1] == "sleeping"
    assistant.ask("hello again")
    await wait_for(lambda: brain.prompts == ["hello again"])


async def test_a_goodnight_reply_cut_off_does_not_sleep(running):
    hub = RecordingHub()
    brain = FakeBrain("Fine.")
    assistant = running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0))
    assistant._sleep_requested = True  # left over from a goodnight reply that was interrupted
    assistant.ask("what time is it")
    await wait_for(lambda: hub.states()[-1:] == ["idle"] and brain.prompts)
    await asyncio.sleep(0.05)
    assert "sleeping" not in hub.states()


class SlowPlayHub:
    """RecordingHub whose browser takes a while to finish the opening music, like the real 12 s clip."""

    def __new__(cls):
        hub = RecordingHub()
        original = hub.broadcast

        async def broadcast(message):
            if message["type"] == "speak" and message["text"] == "":
                hub.sent.append(message)  # music: never confirmed, so only an interruption ends it
                return
            await original(message)

        hub.broadcast = broadcast
        return hub


async def test_the_hotkey_or_typing_cuts_the_launch_music_short(running, tmp_path):
    hub = SlowPlayHub()
    brain = FakeBrain()
    assistant = running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0, opening=make_opening(tmp_path)))
    await wait_for(lambda: len(hub.of_type("speak")) == 1)  # the music started

    assistant.ask("what time is it")
    await wait_for(lambda: brain.prompts == ["what time is it"])
    assert hub.of_type("stop_audio")


async def test_esc_during_the_launch_music_just_stops_it(running, tmp_path):
    hub = SlowPlayHub()
    brain = FakeBrain()
    assistant = running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0, opening=make_opening(tmp_path)))
    await wait_for(lambda: len(hub.of_type("speak")) == 1)
    assistant.stop()
    await wait_for(lambda: hub.of_type("stop_audio") and hub.states()[-1:] == ["idle"])
    assert brain.prompts == []


async def test_the_wake_word_is_heard_over_the_launch_music(running, tmp_path, monkeypatch):
    monkeypatch.setattr("arvex.assistant.UNMUTE_GUARD_SECONDS", 0.0)
    hub, mic = SlowPlayHub(), FakeMic()
    brain = FakeBrain()
    stt = FakeTranscriber(["Arvex, what time is it"])
    running(Assistant(hub, brain, FakeSynth(), stt, mic, WakeWordMatcher(), FAST_VAD, follow_up_seconds=0,
                      opening=make_opening(tmp_path)))
    await wait_for(lambda: len(hub.of_type("speak")) == 1)  # the music is playing and never ends by itself

    mic.say(0.8, silence_after=0.5)
    await wait_for(lambda: brain.prompts == ["what time is it"])
    assert hub.of_type("stop_audio")


async def test_typing_wake_up_while_asleep_just_wakes_it(running):
    hub = RecordingHub()
    brain = FakeBrain()
    assistant = running(Assistant(hub, brain, FakeSynth(), FakeTranscriber([]), FakeMic(), follow_up_seconds=0))
    assistant.ask("go to sleep")
    await wait_for(lambda: hub.states()[-1:] == ["sleeping"])
    assistant.ask("wake up")
    await wait_for(lambda: hub.states()[-1:] == ["listening"])
    assert brain.prompts == []


async def test_waking_plays_no_music_and_answers_what_woke_it(running, tmp_path):
    hub = SlowPlayHub()
    brain = FakeBrain()
    assistant = running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0, opening=make_opening(tmp_path)))
    await wait_for(lambda: len(hub.of_type("speak")) == 1)
    assistant.stop()  # end the launch music
    assistant.ask("go to sleep")
    await wait_for(lambda: hub.states()[-1:] == ["sleeping"])

    assistant.events.put_nowait(Event("wake", "what's the weather"))
    await wait_for(lambda: brain.prompts == ["what's the weather"])
    assert [m for m in hub.of_type("speak") if m["text"] == ""] == hub.of_type("speak")[:1]  # launch music only


class FakeScreens:
    """Records the side screens closing and replaying, as the real Screens would open browsers."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.all = True
        self.plan = ScreenPlan(None, ())

    def close(self) -> None:
        self.calls.append("close")

    def start(self) -> int:
        self.calls.append("start")
        return 0

    def replay(self) -> int:
        self.calls.append("replay")
        return 0

    def screens_sweep(self) -> dict:
        return {"route": [[0, 0], [10, 10]], "from": 1, "to": 2}

    def face_sweep(self) -> dict:
        return {"route": [[0, 0], [10, 10]], "rect": [0, 0, 10, 10], "from": 1, "to": 2}


async def test_sleep_dims_the_side_screens_and_waking_replays_the_sand_on_them(running):
    hub = RecordingHub()
    brain = FakeBrain()
    screens = FakeScreens()
    assistant = running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0, screens=screens))
    assistant.ask("go to sleep")
    await wait_for(lambda: hub.states()[-1:] == ["sleeping"])
    assert screens.calls == []  # they stay open and dim with the face (web/screen.js), so waking is quick
    assistant.ask("what time is it")
    await wait_for(lambda: screens.calls == ["replay"] and brain.prompts == ["what time is it"])
    assert {"type": "state", "state": "idle", "detail": "waking-sand"} in hub.sent
    await wait_for(lambda: hub.of_type("sand") == [{"type": "sand", **screens.face_sweep()}])
    assert hub.sand == screens.screens_sweep()  # the side screens pick it up from /health


async def test_close_all_screens_closes_every_window_and_waking_opens_them_again(running):
    hub = RecordingHub()
    brain = FakeBrain()
    screens = FakeScreens()
    windows: list[str] = []
    assistant = Assistant(hub, brain, FakeSynth(), follow_up_seconds=0, screens=screens)
    assistant.close_windows = lambda: windows.append("closed")
    assistant.open_windows = lambda: windows.append("opened")
    running(assistant)
    assistant.ask("close all screens")
    await wait_for(lambda: hub.states()[-1:] == ["sleeping"] and windows == ["closed"])
    assert screens.calls == ["close"]
    assert SAID_ALL_OFF in [t["text"] for t in hub.of_type("transcript") if t["role"] == "assistant"]
    assistant.ask("hello")
    await wait_for(lambda: windows == ["closed", "opened"] and brain.prompts == ["hello"])
    assert hub.of_type("sand") == []  # the startup sequence gives the reopened windows their sand
    # Asleep again after that: the screens just dim.
    assistant.ask("go to sleep")
    await wait_for(lambda: hub.states()[-1:] == ["sleeping"])
    assert windows == ["closed", "opened"]


async def test_waking_from_close_all_waits_for_the_face_before_replying(running):
    hub = RecordingHub()
    brain = FakeBrain()
    order: list[str] = []
    loop = asyncio.get_running_loop()

    def reconnect():
        order.append("face back")
        hub.clients.add(object())
        hub.connected.set()

    def open_windows():
        time.sleep(0.3)  # the startup sequence takes a while
        loop.call_soon_threadsafe(reconnect)

    assistant = Assistant(hub, brain, FakeSynth(), follow_up_seconds=0, screens=FakeScreens())
    assistant.close_windows = lambda: (hub.clients.clear(), hub.connected.clear())
    assistant.open_windows = open_windows
    running(assistant)
    original = hub.broadcast

    async def broadcast(message):
        if message["type"] == "speak":
            order.append("speak")
        await original(message)

    hub.broadcast = broadcast
    assistant.ask("close all screens")
    await wait_for(lambda: hub.states()[-1:] == ["sleeping"] and not hub.clients)
    order.clear()
    assistant.ask("what time is it")
    await wait_for(lambda: "speak" in order)
    assert order[0] == "face back"  # the reply waited, so it can be heard


async def test_close_all_screens_waits_for_a_face_still_opening_after_a_move(running):
    from arvex.skills import Skill

    class FaceStillOpening(Skill):  # the face_screen skill just after "move to screen 2" (#1964)
        name = "face_screen"

        def __init__(self):
            self.opened = asyncio.Event()

        def match(self, text):
            return None

        async def run(self, ctx, request):
            return ""

        async def moved(self):
            await self.opened.wait()
            windows.append("face opened")

    hub = RecordingHub()
    windows: list[str] = []
    skill = FaceStillOpening()
    assistant = Assistant(hub, FakeBrain(), FakeSynth(), follow_up_seconds=0, screens=FakeScreens(), skills=[skill])
    assistant.close_windows = lambda: windows.append("closed")
    assistant.open_windows = lambda: windows.append("opened")
    running(assistant)
    assistant.ask("close all screens")
    await wait_for(lambda: hub.states()[-1:] == ["sleeping"])
    assert windows == []  # the close waits for the face, or the face would open after it
    skill.opened.set()
    await wait_for(lambda: windows == ["face opened", "closed"])


async def test_close_all_screens_without_windows_to_close_says_so(running):
    hub = RecordingHub()
    assistant = running(Assistant(hub, FakeBrain(), FakeSynth(), follow_up_seconds=0, screens=FakeScreens()))
    assistant.ask("close all screens")
    await wait_for(lambda: SAID_CANT_CLOSE_ALL in [t["text"] for t in hub.of_type("transcript")])
    assert "sleeping" not in hub.states()


async def test_waking_still_tells_the_face_when_there_is_no_sand_to_send(running):
    hub = RecordingHub()
    screens = FakeScreens()
    screens.face_sweep = lambda: None  # e.g. the console covers every side screen
    assistant = running(Assistant(hub, FakeBrain(), FakeSynth(), follow_up_seconds=0, screens=screens))
    assistant.ask("go to sleep")
    await wait_for(lambda: hub.states()[-1:] == ["sleeping"])
    assistant.ask("hello")
    await wait_for(lambda: hub.of_type("sand") == [{"type": "sand"}])  # the face forms at once


async def test_sleep_leaves_a_single_screen_alone(running):
    hub = RecordingHub()
    screens = FakeScreens()
    screens.all = False
    assistant = running(Assistant(hub, FakeBrain(), FakeSynth(), follow_up_seconds=0, screens=screens))
    assistant.ask("go to sleep")
    await wait_for(lambda: hub.states()[-1:] == ["sleeping"])
    assistant.ask("hello")
    await wait_for(lambda: hub.states()[-1:] == ["idle"])
    assert screens.calls == []


async def test_go_quiet_holds_while_asleep(running):
    hub, mic = RecordingHub(), FakeMic()
    assistant = running(Assistant(hub, FakeBrain(), FakeSynth(), FakeTranscriber([]), mic, WakeWordMatcher(),
                                  FAST_VAD, follow_up_seconds=0))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("go quiet")
    await wait_for(lambda: not assistant._wake_on and hub.states()[-1] == "idle")
    assistant.ask("go to sleep")
    await wait_for(lambda: hub.states()[-1:] == ["sleeping"])
    assert assistant._mode == "off"  # asleep, and still not listening for its name
    assistant.trigger()  # the hotkey still wakes it
    await wait_for(lambda: hub.states()[-1:] == ["listening"])
