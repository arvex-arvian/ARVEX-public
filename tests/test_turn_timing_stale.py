"""A turn is timed from its own words, never from an earlier listen's pause (#2004).

The end of a pause (`_heard_at`) was kept until the next reply, so a listen that ended without a turn (a filler, ARVEX's
own voice) left it behind. The next typed or phone turn was then logged "from the end of your pause" with that old
pause as its start, so the bug watcher counted it as a slow spoken turn and "Why slow?" blamed speech to text or the
AI service for time nobody was waiting.
"""

import asyncio
import logging

import pytest

from arvex.assistant import Assistant
from arvex.ownvoice import OwnVoiceFilter

from .fakes import FakeBrain, FakeMic, FakeSynth, FakeTranscriber, RecordingHub
from .test_assistant import FAST_VAD, running, wait_for  # noqa: F401  (running is a fixture)


@pytest.fixture(autouse=True)
def no_unmute_guard(monkeypatch):
    import arvex.assistant as module

    monkeypatch.setattr(module, "UNMUTE_GUARD_SECONDS", 0.0)  # the fake mic's frames all arrive at once


def timing_lines(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith("Turn timing")]


async def start(running, stt, **kwargs):  # noqa: F811
    hub, mic, brain = RecordingHub(), FakeMic(), FakeBrain("Very good, sir.")
    assistant = running(Assistant(hub, brain, FakeSynth(), stt, mic, segmenter_config=FAST_VAD,
                                  follow_up_seconds=0, **kwargs))
    await wait_for(lambda: hub.states() == ["idle"])
    return hub, mic, brain, assistant


async def hear_a_filler(hub, mic, assistant) -> None:
    """A hotkey listen that hears only "Um.": no turn, no reply, back to idle."""
    before = len(hub.states())
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: hub.state == "idle" and len(hub.states()) > before + 1, timeout=5.0)


@pytest.mark.parametrize("trigger", ["typed", "remote"])
async def test_a_typed_or_phone_turn_after_a_filler_is_not_timed_from_its_pause(running, caplog, trigger):  # noqa: F811
    caplog.set_level(logging.INFO, logger="arvex.assistant")
    hub, mic, brain, assistant = await start(running, FakeTranscriber(["Um."]))
    await hear_a_filler(hub, mic, assistant)
    assert brain.prompts == []

    assistant.ask("Play some music", trigger=trigger)
    await wait_for(lambda: timing_lines(caplog))
    assert timing_lines(caplog)[0].startswith("Turn timing (from your typed message): text -, ")
    reply = assistant.speed.recent()[0]
    assert "stt" not in reply.steps  # "Why slow?" never blames speech to text for a turn with no speech
    await wait_for(lambda: hub.state == "idle" and hub.of_type("speak"))  # the turn really ran and was answered
    assert brain.prompts == ["Play some music"]


async def test_a_phone_question_while_a_clip_is_transcribed_is_not_timed_from_that_clip(running, caplog):  # noqa: F811
    caplog.set_level(logging.INFO, logger="arvex.assistant")

    class StuckTranscriber(FakeTranscriber):
        async def transcribe(self, audio, hint=""):
            self.calls.append((len(audio), hint))
            await asyncio.Event().wait()  # room noise still in speech to text when the phone question lands

    stt = StuckTranscriber([])
    hub, mic, brain, assistant = await start(running, stt)
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: stt.calls)
    assistant.ask("Play some music", trigger="remote")
    await wait_for(lambda: timing_lines(caplog))
    assert brain.prompts == ["Play some music"]
    assert timing_lines(caplog)[0].startswith("Turn timing (from your typed message): text -, ")
    assert "stt" not in assistant.speed.recent()[0].steps


async def test_typed_text_after_an_ignored_echo_in_the_same_listen_is_not_timed_from_it(running, caplog):  # noqa: F811
    caplog.set_level(logging.INFO, logger="arvex.assistant")

    class AlwaysEcho(OwnVoiceFilter):
        def begin(self, audio, ended_at, embedding=None):
            class Check:
                async def verdict(self, text):
                    return "text"  # every clip is ARVEX's own voice

                def cancel(self):
                    pass

            return Check()

    hub, mic, brain, assistant = await start(running, FakeTranscriber(["Very good, sir."]), own_voice=AlwaysEcho())
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.6, silence_after=0.6)  # ARVEX's own voice: dropped, and the same listen goes on
    await wait_for(lambda: "ignored ARVEX's own voice" in caplog.text and hub.state == "listening")
    assistant.ask("Play some music")  # typed into the face while it still listens
    await wait_for(lambda: timing_lines(caplog))
    assert brain.prompts == ["Play some music"]
    assert timing_lines(caplog)[0].startswith("Turn timing (from your typed message): text -, ")


async def test_a_spoken_turn_is_still_timed_from_its_own_pause(running, caplog):  # noqa: F811
    caplog.set_level(logging.INFO, logger="arvex.assistant")
    hub, mic, brain, assistant = await start(running, FakeTranscriber(["Um.", "Play some music"]))
    await hear_a_filler(hub, mic, assistant)
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: timing_lines(caplog))
    assert brain.prompts == ["Play some music"]
    line = timing_lines(caplog)[0]
    assert line.startswith("Turn timing (from the end of your pause): text ")
    assert not line.startswith("Turn timing (from the end of your pause): text -")
    assert "stt" in assistant.speed.recent()[0].steps
