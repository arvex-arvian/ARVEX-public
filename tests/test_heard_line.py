"""The numbers-only "Heard:" line logged for every spoken turn (#922): loudness and sureness, never the words."""

import asyncio
import logging
import re

import numpy as np
import pytest

from arvex.assistant import Assistant
from arvex.audio import FRAME_SAMPLES, segment_levels
from arvex.ownvoice import OwnVoiceFilter
from arvex.stt import Transcript
from arvex.vault.redact import RedactingTranscriber, Redactor
from arvex.wake import WakeWordMatcher

from .fakes import FakeBrain, FakeMic, FakeSynth, RecordingHub
from .test_assistant import FAST_VAD, running, wait_for  # noqa: F401  (running is a fixture)

LINE = re.compile(r"^Heard: speech \d+\.\d s, mic peak \d\.\d\d, mic average \d\.\d\d, room \d\.\d{3}, "
                  r"confidence (\d\.\d\d|n/a), model (\S+)$")
WORDS = ("zanzibar", "marmalade", "hunter")  # distinctive words that must never reach an INFO line


class Scored:
    """A scoring transcriber, like faster-whisper's, that can also fail."""

    def __init__(self, results, model_name="small.en"):
        self.results = list(results)
        self.model_name = model_name

    async def transcribe_scored(self, audio, hint=""):
        result = self.results.pop(0) if self.results else ("", 0.0)
        if isinstance(result, Exception):
            raise result
        return Transcript(*result)


@pytest.fixture(autouse=True)
def no_unmute_guard(monkeypatch):
    import arvex.assistant as module

    monkeypatch.setattr(module, "UNMUTE_GUARD_SECONDS", 0.0)  # the fake mic's frames all arrive at once


def heard_lines(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith("Heard:")]


def info_text(caplog) -> str:
    return "\n".join(r.getMessage() for r in caplog.records if r.levelno >= logging.INFO).lower()


async def speak_turns(running, stt, turns=1, **kwargs):  # noqa: F811
    hub, mic, brain = RecordingHub(), FakeMic(), FakeBrain("Very good, sir.")
    assistant = running(Assistant(hub, brain, FakeSynth(), stt, mic, segmenter_config=FAST_VAD,
                                  follow_up_seconds=0, **kwargs))
    await wait_for(lambda: hub.states() == ["idle"])
    for _ in range(turns):
        before = len(hub.states())
        assistant.trigger()
        await wait_for(lambda: hub.state == "listening")
        mic.say(0.6, silence_after=0.6)
        await wait_for(lambda before=before: hub.state == "idle" and len(hub.states()) > before + 1, timeout=5.0)
    return hub, brain, assistant


async def test_a_spoken_turn_logs_one_heard_line_with_numbers_only(running, caplog):  # noqa: F811
    caplog.set_level(logging.DEBUG)
    _, brain, _ = await speak_turns(running, Scored([("Play zanzibar marmalade please", 0.834)]))
    await wait_for(lambda: brain.prompts)
    lines = heard_lines(caplog)
    assert len(lines) == 1, lines
    match = LINE.match(lines[0])
    assert match, lines[0]
    assert match[1] == "0.83" and match[2] == "small.en"
    assert "mic peak 0.14" in lines[0]  # FakeMic speaks a 0.2 sine: an RMS of 0.2 / sqrt(2)
    assert not any(word in info_text(caplog) for word in WORDS)
    assert "Transcript: 'Play zanzibar marmalade please'" in caplog.text  # the words stay at DEBUG


async def test_the_model_in_use_is_logged_so_a_fallback_shows(running, caplog):  # noqa: F811
    caplog.set_level(logging.INFO)
    await speak_turns(running, Scored([("Play zanzibar", 0.9)], model_name="base.en"))
    await wait_for(lambda: heard_lines(caplog))
    assert heard_lines(caplog)[0].endswith(", model base.en")


async def test_dropped_turns_still_log_their_heard_line(running, caplog):  # noqa: F811
    caplog.set_level(logging.INFO)
    _, brain, _ = await speak_turns(running, Scored([("Um.", 0.4), ("", 0.0)]), turns=2)  # filler, then empty
    await wait_for(lambda: len(heard_lines(caplog)) == 2)
    assert brain.prompts == []
    assert [LINE.match(x)[1] for x in heard_lines(caplog)] == ["0.40", "0.00"]


async def test_a_masked_password_turn_logs_numbers_and_never_the_words(running, caplog):  # noqa: F811
    caplog.set_level(logging.DEBUG)
    redactor = Redactor()
    redactor.learn("hunter2marmalade")
    stt = RedactingTranscriber(Scored([("my password is hunter2marmalade zanzibar", 0.95)]), redactor)
    _, brain, _ = await speak_turns(running, stt)
    await wait_for(lambda: "Dropped a turn" in caplog.text)
    lines = heard_lines(caplog)
    assert len(lines) == 1 and LINE.match(lines[0])[1] == "n/a"  # the mask carries no score
    assert lines[0].endswith(", model small.en")  # read through the redacting wrapper
    assert brain.prompts == [] and not any(word in info_text(caplog) for word in WORDS)


async def test_a_failed_transcription_logs_confidence_n_a(running, caplog):  # noqa: F811
    caplog.set_level(logging.INFO)
    _, brain, _ = await speak_turns(running, Scored([RuntimeError("model crashed"), ("Play zanzibar", 0.9)]), turns=2)
    await wait_for(lambda: brain.prompts == ["Play zanzibar"])
    assert [LINE.match(x)[1] for x in heard_lines(caplog)] == ["n/a", "0.90"]


async def test_a_transcriber_without_a_model_name_or_score_says_n_a(running, caplog):  # noqa: F811
    caplog.set_level(logging.INFO)

    class Plain:
        async def transcribe(self, audio, hint=""):
            return "Play zanzibar"

    await speak_turns(running, Plain())
    await wait_for(lambda: heard_lines(caplog))
    match = LINE.match(heard_lines(caplog)[0])
    assert (match[1], match[2]) == ("n/a", "n/a")


async def test_arvexs_own_voice_is_dropped_but_still_logged(running, caplog):  # noqa: F811
    caplog.set_level(logging.INFO)

    class EchoFirst(OwnVoiceFilter):
        def __init__(self):
            super().__init__()
            self.verdicts = ["text", None]

        def begin(self, audio, ended_at, embedding=None):
            owner = self

            class Check:
                async def verdict(self, text):
                    return owner.verdicts.pop(0)

                def cancel(self):
                    pass

            return Check()

    hub, mic, brain = RecordingHub(), FakeMic(), FakeBrain("Very good, sir.")
    stt = Scored([("Once upon a time zanzibar", 0.7), ("Play marmalade", 0.8)])
    assistant = running(Assistant(hub, brain, FakeSynth(), stt, mic, segmenter_config=FAST_VAD,
                                  follow_up_seconds=0, own_voice=EchoFirst()))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.6, silence_after=0.6)  # ARVEX's own voice: dropped, and the same turn listens on
    await wait_for(lambda: "ignored ARVEX's own voice" in caplog.text and hub.state == "listening")
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: brain.prompts == ["Play marmalade"])
    assert [LINE.match(x)[1] for x in heard_lines(caplog)] == ["0.70", "0.80"]


async def test_the_wake_word_with_a_command_logs_one_heard_line(running, caplog):  # noqa: F811
    caplog.set_level(logging.INFO)
    hub, mic, brain = RecordingHub(), FakeMic(), FakeBrain("Very good, sir.")
    stt = Scored([("Arvex, play zanzibar marmalade.", 0.77)])
    running(Assistant(hub, brain, FakeSynth(), stt, mic, WakeWordMatcher(), FAST_VAD, follow_up_seconds=0))
    await wait_for(lambda: hub.states() == ["idle"])
    mic.say(0.8, silence_after=0.5)
    await wait_for(lambda: brain.prompts == ["play zanzibar marmalade"])
    lines = heard_lines(caplog)
    assert len(lines) == 1 and LINE.match(lines[0])[1] == "0.77"
    assert not any(word in info_text(caplog) for word in WORDS)


async def test_overheard_speech_and_a_wake_alone_log_nothing_until_the_turn(running, caplog):  # noqa: F811
    caplog.set_level(logging.INFO)
    hub, mic, brain = RecordingHub(), FakeMic(), FakeBrain("Very good, sir.")
    stt = Scored([("The zanzibar weather on TV.", 0.9), ("Arvex.", 0.6), ("Play marmalade", 0.8)])
    running(Assistant(hub, brain, FakeSynth(), stt, mic, WakeWordMatcher(), FAST_VAD, follow_up_seconds=0))
    await wait_for(lambda: hub.states() == ["idle"])
    mic.say(0.8, silence_after=0.5)  # not for ARVEX: no line at all
    mic.say(0.5, silence_after=0.5)  # the wake word alone: the listen after it is the turn
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.8, silence_after=0.5)
    await wait_for(lambda: brain.prompts == ["Play marmalade"])
    assert [LINE.match(x)[1] for x in heard_lines(caplog)] == ["0.80"]


async def test_typed_turns_log_no_heard_line(running, caplog):  # noqa: F811
    caplog.set_level(logging.INFO)
    hub, brain = RecordingHub(), FakeBrain("Very good, sir.")
    assistant = running(Assistant(hub, brain, FakeSynth(), Scored([]), FakeMic(), segmenter_config=FAST_VAD,
                                  follow_up_seconds=0))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("Play zanzibar")
    await wait_for(lambda: brain.prompts == ["Play zanzibar"])
    await asyncio.sleep(0.05)
    assert heard_lines(caplog) == []


async def test_typed_text_that_cuts_into_transcription_logs_no_heard_line(running, caplog):  # noqa: F811
    caplog.set_level(logging.INFO)
    release = asyncio.Event()

    class Slow(Scored):
        async def transcribe_scored(self, audio, hint=""):
            await release.wait()
            return Transcript("Play marmalade", 0.9)

    hub, mic, brain = RecordingHub(), FakeMic(), FakeBrain("Very good, sir.")
    assistant = running(Assistant(hub, brain, FakeSynth(), Slow([]), mic, segmenter_config=FAST_VAD,
                                  follow_up_seconds=0))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: hub.sent and hub.sent[-1].get("detail") == "transcribing")
    assistant.ask("Play zanzibar")
    await wait_for(lambda: brain.prompts == ["Play zanzibar"])
    release.set()
    assert heard_lines(caplog) == []


async def test_a_failure_while_logging_never_breaks_the_turn(running, caplog, monkeypatch):  # noqa: F811
    import arvex.assistant as module

    def broken(audio):
        raise ValueError("bad audio")

    monkeypatch.setattr(module, "segment_levels", broken)
    caplog.set_level(logging.INFO)
    _, brain, _ = await speak_turns(running, Scored([("Play zanzibar", 0.9)]))
    await wait_for(lambda: brain.prompts == ["Play zanzibar"])
    assert heard_lines(caplog) == [] and "Couldn't log the mic level of a turn" in caplog.text


# --- the levels ---------------------------------------------------------------------------------


def test_segment_levels_gives_the_loudest_frame_and_the_whole_clip():
    quiet = np.full(FRAME_SAMPLES * 3, 0.05, dtype=np.float32)
    loud = np.full(FRAME_SAMPLES, 0.4, dtype=np.float32)
    peak, average = segment_levels(np.concatenate([quiet, loud]))
    assert abs(peak - 0.4) < 1e-6
    assert abs(average - np.sqrt((3 * 0.05 ** 2 + 0.4 ** 2) / 4)) < 1e-6


def test_segment_levels_of_empty_and_short_clips():
    assert segment_levels(np.zeros(0, dtype=np.float32)) == (0.0, 0.0)
    peak, average = segment_levels(np.full(100, 0.3, dtype=np.float32))  # shorter than one frame
    assert abs(peak - 0.3) < 1e-6 and abs(average - 0.3) < 1e-6
