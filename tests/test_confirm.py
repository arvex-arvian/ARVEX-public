"""Spoken confirmation before a risky tool runs (#48). Fake voice, fake STT, fake clock."""

import asyncio

import pytest

from arvex.assistant import Assistant
from arvex.confirm import (
    BUSY,
    CANCELLED_NO,
    CANCELLED_SILENCE,
    CANCELLED_STRONG,
    CANCELLED_UNCLEAR,
    CANCELLED_UNCLEAR_AGAIN,
    ERROR,
    ESCAPE,
    FAILED,
    PLAYED,
    REASK,
    SILENCE,
    SPEECH,
    TAP,
    TAP_NOT_ENOUGH,
    TYPED,
    Heard,
    SpokenConfirmer,
    describe_action,
)
from arvex.memory import is_confirm_no, is_confirm_yes
from arvex.tools import Tier
from arvex.tools.policy import ToolPolicy

from .fakes import FakeBrain, FakeMic, FakeSynth, FakeTranscriber, RecordingHub
from .test_assistant import FAST_VAD, wait_for
from .test_tools import Echo


@pytest.fixture(autouse=True)
def no_echo_guard(monkeypatch):
    monkeypatch.setattr("arvex.assistant.UNMUTE_GUARD_SECONDS", 0.0)  # the fake mic has no echo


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


class Text(Echo):
    name = "send_text"

    def describe(self, args):
        return "Text Dilshan that the build has finished"


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class FakeIO:
    """Scripted answers; silence moves the fake clock to the end of the window."""

    def __init__(self, clock, asked=PLAYED, answers=()):
        self.clock, self.asked, self.answers = clock, asked, list(answers)
        self.lines, self.hears = [], []

    async def ask(self, line):
        self.lines.append(line)
        return Heard(self.asked)

    async def hear(self, timeout):
        self.hears.append(timeout)
        heard = self.answers.pop(0) if self.answers else Heard(SILENCE)
        if heard.kind == SILENCE:
            self.clock.now += timeout
        return heard

    async def say(self, line):
        self.lines.append(line)


async def run(tier, *answers, asked=PLAYED):
    clock = FakeClock()
    io = FakeIO(clock, asked, answers)
    ok = await SpokenConfirmer(io, clock)(Text(), {}, tier)
    return ok, io


def speech(text):
    return Heard(SPEECH, text)


@pytest.mark.parametrize("text", ["yes", "Yeah.", "go ahead", "do it", "sure", "yes, go ahead"])
async def test_confirm_tier_runs_on_a_clear_yes(text):
    ok, io = await run(Tier.CONFIRM, speech(text))
    assert ok and len(io.lines) == 1
    assert io.lines[0] == "Text Dilshan that the build has finished. Shall I go ahead?"


@pytest.mark.parametrize("text", ["no", "cancel", "stop", "don't", "never mind", "forget it", "leave it", "nope"])
async def test_a_no_cancels_with_a_line(text):
    ok, io = await run(Tier.CONFIRM, speech(text))
    assert not ok and io.lines[-1] in CANCELLED_NO


@pytest.mark.parametrize("text", ["what's the weather?", "cancel the build", "is that safe?", "", "maybe"])
async def test_unclear_or_unrelated_speech_is_asked_once_more_then_cancelled(text):
    # #1963: one "Sorry, was that a yes?", then a cancel; it is never retried after that
    ok, io = await run(Tier.CONFIRM, speech(text), speech(text), speech("yes"))
    assert not ok and io.lines[-1] in CANCELLED_UNCLEAR_AGAIN and io.lines.count(REASK) == 1
    assert len(io.hears) == 2  # the third answer, "yes", is never listened for


async def test_silence_for_ten_seconds_cancels():
    ok, io = await run(Tier.CONFIRM)
    assert not ok and io.lines[-1] in CANCELLED_SILENCE
    assert io.hears == [10.0]


async def test_stt_error_cancels_like_silence():
    ok, io = await run(Tier.CONFIRM, Heard(ERROR))
    assert not ok and io.lines[-1] in CANCELLED_SILENCE


async def test_typed_text_never_confirms():
    ok, io = await run(Tier.CONFIRM, Heard(TYPED, "yes"))
    assert not ok and io.lines[-1] in CANCELLED_UNCLEAR


async def test_strong_needs_the_full_phrase():
    ok, io = await run(Tier.STRONG, speech("Yes, do it."))
    assert ok and "That can't be undone, so say 'yes, do it'" in io.lines[0]


@pytest.mark.parametrize("text", ["yes", "ok", "sure", "go ahead"])
async def test_bare_yes_cancels_a_strong_action(text):
    ok, io = await run(Tier.STRONG, speech(text))
    assert not ok and io.lines[-1] in CANCELLED_STRONG


async def test_strong_no_and_unclear_cancel():
    assert not (await run(Tier.STRONG, speech("no")))[0]
    assert not (await run(Tier.STRONG, speech("weather")))[0]


async def test_a_tap_confirms_confirm_tier_without_a_line():
    ok, io = await run(Tier.CONFIRM, Heard(TAP))
    assert ok and len(io.lines) == 1


async def test_a_tap_while_the_question_plays_confirms_confirm_tier():
    ok, io = await run(Tier.CONFIRM, asked=TAP)
    assert ok and io.hears == []


async def test_a_tap_does_not_confirm_strong_and_the_action_stays_pending():
    ok, io = await run(Tier.STRONG, Heard(TAP), speech("yes, do it"))
    assert ok and io.lines[1] == TAP_NOT_ENOUGH


async def test_a_tap_on_strong_then_silence_cancels_at_the_original_deadline():
    clock = FakeClock()

    class SlowSay(FakeIO):
        async def say(self, line):
            await super().say(line)
            self.clock.now += 4  # the tap line takes time to speak

    io = SlowSay(clock, answers=[Heard(TAP)])
    assert not await SpokenConfirmer(io, clock)(Text(), {}, Tier.STRONG)
    assert io.hears == [10.0, 6.0]


async def test_escape_cancels_silently_on_both_tiers():
    for tier in (Tier.CONFIRM, Tier.STRONG):
        ok, io = await run(tier, Heard(ESCAPE))
        assert not ok and len(io.lines) == 1
    ok, io = await run(Tier.CONFIRM, asked=ESCAPE)
    assert not ok and len(io.lines) == 1


async def test_voice_that_cannot_speak_the_question_cancels_without_listening():
    ok, io = await run(Tier.CONFIRM, speech("yes"), asked=FAILED)
    assert not ok and io.hears == [] and io.lines[-1] in CANCELLED_SILENCE


async def test_a_second_request_while_one_is_pending_is_refused():
    clock = FakeClock()
    release = asyncio.Event()

    class Slow(FakeIO):
        async def hear(self, timeout):
            await release.wait()
            return speech("yes")

    io = Slow(clock)
    confirmer = SpokenConfirmer(io, clock)
    first = asyncio.create_task(confirmer(Text(), {}, Tier.CONFIRM))
    await wait_for(lambda: confirmer.pending)
    assert not await confirmer(Text(), {}, Tier.CONFIRM)
    assert io.lines[-1] == BUSY
    release.set()
    assert await first and not confirmer.pending


def test_description_falls_back_and_is_capped():
    class Plain(Echo):
        name = "open_door"

    assert describe_action(Plain(), {"secret": "x"}, Tier.CONFIRM) == "I'd like to use open door. Shall I?"

    class Long(Echo):
        def describe(self, args):
            return " ".join(["word"] * 80)

    assert describe_action(Long(), {}, Tier.CONFIRM).count("word") == 15
    assert "and so on" in describe_action(Long(), {}, Tier.CONFIRM)

    class Broken(Echo):
        def describe(self, args):
            raise KeyError("x")

    assert "I'd like to use" in describe_action(Broken(), {}, Tier.CONFIRM)


def test_answer_matchers():
    assert is_confirm_yes("Yeah, go ahead!") and not is_confirm_yes("yes do it now please maybe")
    assert is_confirm_no("Stop.") and is_confirm_no("Forget it") and not is_confirm_no("stop the music")


# --- through the real assistant: voice, hub, mic and a brain that asks ------------------------------

class _Gated:
    def __init__(self, tool, tier):
        self.name, self.describe, self.tier = tool.name, tool.describe, tier


class AskingBrain(FakeBrain):
    """Asks to run a tool in the middle of its reply, like the real brain does."""

    def __init__(self, tier=Tier.CONFIRM, filler=False):
        super().__init__()
        self.tier, self.filler = tier, filler
        self.tool = Text()
        self.confirm = None
        self.ran = []

    async def reply(self, text):
        self.prompts.append(text)
        yield "Right away. "
        if self.filler:
            yield "One moment. "
        if await ToolPolicy().authorize(_Gated(self.tool, self.tier), {}, self.confirm):
            self.ran.append(text)
            yield "Sent. "
        else:
            yield "Left it. "


def build(running, transcriber, tier=Tier.CONFIRM, clock=None, synth=None, hold=False, **kw):
    hub, mic = RecordingHub(), FakeMic()
    hub.hold = hold
    brain = AskingBrain(tier, **kw)
    synth = synth or FakeSynth()
    extra = {"clock": clock} if clock else {}
    assistant = running(Assistant(hub, brain, synth, transcriber, mic, segmenter_config=FAST_VAD,
                                  follow_up_seconds=0, **extra))
    brain.confirm = assistant.confirm_tool
    return assistant, brain, hub, mic, synth


async def start(assistant, hub):
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("send it")


async def test_voice_yes_runs_the_tool_and_the_answer_is_not_a_turn(running):
    assistant, brain, hub, mic, synth = build(running, FakeTranscriber(["Yes, go ahead."]))
    await start(assistant, hub)
    await wait_for(lambda: hub.state == "listening")
    assert synth.texts[:2] == ["Right away.", "Text Dilshan that the build has finished. Shall I go ahead?"]
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: brain.ran)
    await wait_for(lambda: hub.state == "idle")
    assert brain.prompts == ["send it"]  # the yes never reached the brain as a turn
    assert synth.texts[-1] == "Sent."


async def test_mic_stays_closed_until_the_question_has_been_spoken(running):
    assistant, brain, hub, mic, synth = build(running, FakeTranscriber(["yes"]), hold=True)
    await start(assistant, hub)
    await wait_for(lambda: len(hub.of_type("speak")) == 1)  # "Right away." is playing
    await hub.handle_message({"type": "played", "id": hub.of_type("speak")[0]["id"]})
    await wait_for(lambda: len(hub.of_type("speak")) == 2)  # the question is playing
    assert hub.state != "listening" and assistant._mode != "listen"
    await hub.handle_message({"type": "played", "id": hub.of_type("speak")[1]["id"]})
    await wait_for(lambda: hub.state == "listening")


async def test_silence_cancels_on_the_fake_clock(running):
    clock = FakeClock()
    assistant, brain, hub, mic, synth = build(running, FakeTranscriber([]), clock=clock)
    await start(assistant, hub)
    await wait_for(lambda: hub.state == "listening")
    clock.now += 11
    await wait_for(lambda: hub.state == "idle")
    assert brain.ran == [] and synth.texts[-1] == "Left it."
    assert any(t in CANCELLED_SILENCE for t in synth.texts)


async def test_unrelated_speech_cancels_and_is_never_sent_to_claude(running):
    assistant, brain, hub, mic, synth = build(running, FakeTranscriber(["What's the weather?", "Hmm."]))
    await start(assistant, hub)
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: REASK in synth.texts and hub.state == "listening")  # #1963: asked once more
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: hub.state == "idle")
    assert brain.ran == [] and brain.prompts == ["send it"]
    assert any(t in CANCELLED_UNCLEAR_AGAIN for t in synth.texts)


async def test_speech_to_text_failure_cancels(running):
    class Broken(FakeTranscriber):
        async def transcribe(self, audio, hint=""):
            raise RuntimeError("model gone")

    assistant, brain, hub, mic, synth = build(running, Broken([]))
    await start(assistant, hub)
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: synth.texts[-1] == "Left it.")
    assert brain.ran == []


async def test_click_or_hotkey_confirms_confirm_tier(running):
    assistant, brain, hub, mic, synth = build(running, FakeTranscriber([]))
    await start(assistant, hub)
    await wait_for(lambda: hub.state == "listening")
    assistant.trigger()
    await wait_for(lambda: brain.ran)
    await wait_for(lambda: hub.state == "idle")
    assert assistant.events.empty()  # the click did not also start a normal wake turn


async def test_click_does_not_confirm_strong_and_the_phrase_then_runs_it(running):
    assistant, brain, hub, mic, synth = build(running, FakeTranscriber(["yes, do it"]), tier=Tier.STRONG)
    await start(assistant, hub)
    await wait_for(lambda: hub.state == "listening")
    heard_before = hub.states().count("listening")
    assistant.trigger()
    await wait_for(lambda: TAP_NOT_ENOUGH in synth.texts)
    assert brain.ran == []
    # Wait for the mic to open again after the line, not the "listening" left over from before
    # the tap: on a slow runner the speech was played while the line was still being spoken.
    await wait_for(lambda: hub.states().count("listening") > heard_before)
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: brain.ran)


async def test_escape_cancels(running):
    assistant, brain, hub, mic, synth = build(running, FakeTranscriber([]))
    await start(assistant, hub)
    await wait_for(lambda: hub.state == "listening")
    assistant.stop()
    await wait_for(lambda: hub.state == "idle")
    assert brain.ran == [] and synth.texts[-1] == "Left it."
    assert assistant.events.empty()


async def test_the_filler_line_does_not_play_over_the_window(running):
    assistant, brain, hub, mic, synth = build(running, FakeTranscriber([]), filler=True)
    await start(assistant, hub)
    await wait_for(lambda: hub.state == "listening")
    assistant.stop()
    await wait_for(lambda: hub.state == "idle")
    assert "One moment." not in synth.texts


async def test_without_a_voice_the_action_is_not_confirmed(running):
    transcriber = FakeTranscriber(["yes"])
    assistant, brain, hub, mic, synth = build(running, transcriber, synth=FakeSynth(fail=True))
    await start(assistant, hub)
    await wait_for(lambda: brain.prompts and hub.state == "idle" and hub.of_type("error"), timeout=10)
    assert brain.ran == [] and transcriber.calls == []


async def test_a_tap_before_the_question_is_heard_confirms_nothing(running):
    assistant, brain, hub, mic, synth = build(running, FakeTranscriber([]), hold=True)
    await start(assistant, hub)
    await wait_for(lambda: len(hub.of_type("speak")) == 1)  # "Right away." plays, the question is queued
    assistant.trigger()
    await hub.handle_message({"type": "played", "id": hub.of_type("speak")[0]["id"]})
    await wait_for(lambda: len(hub.of_type("speak")) == 2)  # the question itself is playing now
    assert brain.ran == []
    assistant.trigger()  # a tap during the question counts for a CONFIRM action
    await wait_for(lambda: brain.ran)


async def test_typed_text_during_the_window_cancels_and_is_not_lost(running):
    assistant, brain, hub, mic, synth = build(running, FakeTranscriber([]))
    await start(assistant, hub)
    await wait_for(lambda: hub.state == "listening")
    assistant.ask("what time is it")
    await wait_for(lambda: brain.prompts == ["send it", "what time is it"])
    assert brain.ran == []


# ---------------------------------------------------------------- voice lock on the yes (#131)


class FakeCheck:
    def __init__(self, verdict, reason="ok", score=0.7):
        from arvex.voiceid import SpeakerResult

        self._result = SpeakerResult(verdict, "wake", score if verdict != "unknown" else None, reason)

    async def result(self, timeout=None):
        return self._result


def voiced(text, verdict, reason="ok"):
    return Heard(SPEECH, text, FakeCheck(verdict, reason))


async def locked_run(tier, *answers, lock=True):
    clock = FakeClock()
    io = FakeIO(clock, PLAYED, answers)
    refused = []

    async def on_refused(tool, result):
        refused.append(result.verdict if result is not None else None)

    ok = await SpokenConfirmer(io, clock, lock_on=lambda: lock, on_lock_refused=on_refused)(Text(), {}, tier)
    return ok, io, refused


async def test_lock_off_works_as_before_even_for_another_voice():
    ok, _, refused = await locked_run(Tier.CONFIRM, voiced("yes", "no_match"), lock=False)
    assert ok and refused == []


async def test_lock_on_and_dilshans_yes_runs():
    ok, _, refused = await locked_run(Tier.CONFIRM, voiced("yes, go ahead", "match"))
    assert ok and refused == []


async def test_lock_on_and_another_voice_cancels_at_once():
    ok, io, refused = await locked_run(Tier.CONFIRM, voiced("yes", "no_match"), voiced("yes", "match"))
    assert not ok and refused == ["no_match"]
    assert io.lines[-1] == "That yes wasn't your voice, so I've left it." and len(io.hears) == 1


async def test_a_short_yes_gets_one_request_for_more_then_runs_on_a_match():
    ok, io, refused = await locked_run(Tier.CONFIRM, voiced("yes", "unknown", "too_short"),
                                       voiced("yes, go ahead", "match"))
    assert ok and refused == [] and "Say 'yes, go ahead' so I know it's you." in io.lines


async def test_a_second_unsure_yes_cancels_and_points_to_the_hotkey():
    ok, io, refused = await locked_run(Tier.CONFIRM, voiced("yes", "unknown", "too_short"),
                                       voiced("yes", "unknown", "timeout"))
    assert not ok and refused == ["unknown"] and "hotkey" in io.lines[-1]


async def test_a_spoken_yes_with_no_check_at_all_is_never_approved_while_locked():
    ok, _, refused = await locked_run(Tier.CONFIRM, speech("yes"), speech("yes"))
    assert not ok and refused == [None]


async def test_strong_needs_the_phrase_and_the_voice():
    ok, io, _ = await locked_run(Tier.STRONG, voiced("yes, do it", "unknown", "too_short"),
                                 voiced("yes, do it", "match"))
    assert ok and "Say 'yes, do it' again so I know it's you." in io.lines
    ok, _, refused = await locked_run(Tier.STRONG, voiced("yes, do it", "no_match"))
    assert not ok and refused == ["no_match"]


async def test_anyone_may_say_no_and_a_tap_still_confirms():
    ok, _, refused = await locked_run(Tier.CONFIRM, voiced("no", "no_match"))
    assert not ok and refused == []
    ok, _, refused = await locked_run(Tier.CONFIRM, Heard(TAP))
    assert ok and refused == []


async def test_turning_the_lock_off_by_voice_turns_the_check_off():
    from arvex.tools.policy import ToolPolicy

    policy = ToolPolicy(voice_lock="actions")
    clock = FakeClock()
    io = FakeIO(clock, PLAYED, [voiced("yes", "no_match")])
    confirmer = SpokenConfirmer(io, clock, lock_on=lambda: policy.voice_lock != "off")
    policy.voice_lock = "off"  # what "turn voice lock off" does
    assert await confirmer(Text(), {}, Tier.CONFIRM)
