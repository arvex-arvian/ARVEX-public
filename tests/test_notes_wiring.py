"""Meeting notes in the assistant: when the capture opens and closes, and the mic being opened once."""

import asyncio

import pytest

from arvex import assistant as assistant_module
from arvex.assistant import Assistant, Event
from arvex.notes.capture import CaptureUnavailable
from arvex.notes.messages import NOTHING_TO_HEAR
from arvex.notes.session import LINE_START, LINE_STOP
from arvex.notes.transcribe import TranscriptLine

from .fakes import FakeBrain, FakeMic, FakeSynth, RecordingHub
from .test_assistant import wait_for
from .test_notes_capture import tone


class FakeRunner:
    """Records what the assistant asks of a runner, and what had been said aloud at the time."""

    def __init__(self, synth, fail=None, stop_error=None):
        self.synth, self.fail, self.stop_error = synth, fail, stop_error
        self.log = []
        self.lines = [TranscriptLine(1.0, 2.0, "hello")]
        self.crash = None
        self.mic = None

    async def start(self):
        if self.fail:
            raise self.fail
        self.log.append("start")

    async def stop_capture(self):
        self.log.append(("stop_capture", list(self.synth.texts)))

    async def stop(self):
        self.log.append(("stop", list(self.synth.texts)))
        if self.stop_error:
            raise self.stop_error
        return self.lines

    def abort(self):
        self.log.append("abort")


@pytest.fixture(autouse=True)
def fast_poll(monkeypatch):
    monkeypatch.setattr(assistant_module, "NOTES_POLL_SECONDS", 0.01)


@pytest.fixture
async def office():
    tasks = []

    def start(runner_kwargs=None, mic=None):
        hub, synth = RecordingHub(), FakeSynth()
        runner = FakeRunner(synth, **(runner_kwargs or {}))

        def factory(session, mic_feed, source, on_notice, on_crash):
            runner.mic, runner.crash, runner.source = mic_feed, on_crash, source
            return runner

        assistant = Assistant(hub, FakeBrain(), synth, mic=mic, follow_up_seconds=0, notes_runner_factory=factory)
        ended = []

        async def on_ended(session, reason, lines, speak=True):
            ended.append((reason, lines))

        assistant._on_notes_ended = on_ended
        tasks.append(asyncio.create_task(assistant.run()))
        return assistant, hub, synth, runner, ended

    yield start
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


def wake(assistant, text):
    assistant.events.put_nowait(Event("wake", text))


async def test_stop_closes_the_streams_before_the_stop_line_and_hands_over_the_transcript(office):
    assistant, hub, synth, runner, ended = office()
    await wait_for(lambda: hub.state == "idle")
    wake(assistant, "take notes")
    await wait_for(lambda: hub.state == "notes")
    assert runner.log == ["start"] and assistant.notes_running()
    wake(assistant, "stop notes")
    await wait_for(lambda: assistant.notes is None and ended)
    assert runner.log[1] == ("stop_capture", [LINE_START])  # the stop line was not spoken yet
    assert runner.log[2] == ("stop", [LINE_START, LINE_STOP])
    assert ended == [("stopped", runner.lines)]
    assert not assistant.notes_running() and assistant._notes_mic is None and not hub.notes_active


async def test_the_mic_is_opened_once_and_its_frames_are_shared_with_notes(office):
    mic = FakeMic()
    assistant, hub, synth, runner, _ = office(mic=mic)
    await wait_for(lambda: hub.state == "idle")
    mic.queue.put_nowait(tone(0.1))  # before notes: not shared
    await asyncio.sleep(0.05)
    wake(assistant, "take notes")
    await wait_for(lambda: hub.state == "notes")
    runner.mic.start()  # what DualCapture does with its device
    mic.queue.put_nowait(tone(0.3))
    frame = await asyncio.wait_for(runner.mic.read(), 2)
    assert float(frame[0]) == pytest.approx(0.3)
    wake(assistant, "stop notes")
    await wait_for(lambda: assistant.notes is None)
    assert assistant._notes_mic is None


async def test_notes_do_not_start_when_nothing_can_be_heard(office):
    assistant, hub, synth, runner, _ = office(dict(fail=CaptureUnavailable(NOTHING_TO_HEAR)))
    await wait_for(lambda: hub.state == "idle")
    wake(assistant, "take notes")
    await wait_for(lambda: NOTHING_TO_HEAR in " ".join(synth.texts))
    await wait_for(lambda: hub.state == "idle")
    assert assistant.notes is None and not hub.notes_active and not assistant.notes_running()
    assert assistant._notes_runner is None and assistant._notes_mic is None


async def test_a_crashed_worker_ends_the_session_and_clears_the_recording_sign(office):
    assistant, hub, synth, runner, ended = office()
    await wait_for(lambda: hub.state == "idle")
    wake(assistant, "take notes")
    await wait_for(lambda: hub.state == "notes")
    runner.crash()
    await wait_for(lambda: assistant.notes is None and ended)
    assert not hub.notes_active and synth.texts[-1] == LINE_STOP
    assert [entry[0] for entry in runner.log[1:]] == ["stop_capture", "stop"]


async def test_a_transcript_that_cannot_finish_still_ends_the_session(office):
    assistant, hub, synth, runner, ended = office(dict(stop_error=RuntimeError("boom")))
    await wait_for(lambda: hub.state == "idle")
    wake(assistant, "take notes")
    await wait_for(lambda: hub.state == "notes")
    wake(assistant, "stop notes")
    await wait_for(lambda: assistant.notes is None and ended)
    assert not assistant.notes_running() and assistant._notes_runner is None


async def test_the_source_chosen_by_voice_is_the_one_the_meeting_records(office):
    assistant, hub, synth, runner, ended = office()
    await wait_for(lambda: hub.state == "idle")
    wake(assistant, "take notes from my mic only")
    await wait_for(lambda: assistant.notes_source == "mic")
    await wait_for(lambda: hub.state == "idle")
    wake(assistant, "take notes")
    await wait_for(lambda: hub.state == "notes")
    assert runner.source == "mic"  # not the settings' "both", which would record the call too
    wake(assistant, "stop notes")
    await wait_for(lambda: assistant.notes is None and ended)


class MutingMic(FakeMic):
    """Like the real Microphone: frames that arrive while muted are dropped on the audio thread."""

    def feed(self, frame):
        if not self.muted:
            self.queue.put_nowait(frame)


async def test_notes_hear_the_mic_even_when_arvex_is_not_listening(office):
    mic = MutingMic()
    assistant, hub, synth, runner, _ = office(mic=mic)  # no wake word: the mic mode is OFF between turns
    assert assistant.wake is None
    await wait_for(lambda: hub.state == "idle")
    assistant._set_mode(assistant_module.LISTEN)  # a turn, then back to OFF, which mutes the mic
    assistant._set_mode(assistant_module.OFF)
    assert mic.muted
    wake(assistant, "take notes")
    await wait_for(lambda: hub.state == "notes" and not mic.muted)
    runner.mic.start()
    mic.feed(tone(0.3))
    frame = await asyncio.wait_for(runner.mic.read(), 2)
    assert float(frame[0]) == pytest.approx(0.3)
    wake(assistant, "stop notes")
    await wait_for(lambda: assistant.notes is None and hub.state == "idle")
    assert mic.muted  # muted again once notes end
