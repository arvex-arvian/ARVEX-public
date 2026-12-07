"""The generic guided-session hook: a skill's Session listens several times, and nothing goes to Claude (#682)."""

import asyncio

from arvex.assistant import Assistant
from arvex.skills import SKILL_FAILED, Heard, Session, Skill

from .fakes import FakeBrain, FakeMic, FakeSynth, FakeTranscriber, RecordingHub
from .test_assistant import FAST_VAD, running, wait_for  # noqa: F401  (running is a fixture)


class Script(Session):
    """Does what `steps` says with the IO it is given, and records what it saw."""

    def __init__(self, steps, closing="All done.", max_seconds=600.0):
        self.steps, self.closing, self.max_seconds = steps, closing, max_seconds
        self.heard: list[Heard] = []

    async def run(self, io):
        await io.show({"title": "Test", "text": "Read me", "step": 1, "total": 2, "result": None})
        for step in self.steps:
            if step == "say":
                self.said_ok = await io.say("Read this one.")
            else:
                self.heard.append(await io.listen(step))
                if self.heard[-1].stopped:
                    break
        return self.closing


class GuideSkill(Skill):
    name = "guide_test"

    def __init__(self, session):
        self._session = session

    def session(self, ctx, request):
        return self._session if request == "start the guide" else None


def build(session, mic=None, transcribed=(), brain=None):
    hub = RecordingHub()
    brain = brain or FakeBrain()
    stt = FakeTranscriber(list(transcribed)) if mic is not None else None
    assistant = Assistant(hub, brain, FakeSynth(), stt, mic, segmenter_config=FAST_VAD, follow_up_seconds=0,
                          skills=[GuideSkill(session)])
    return hub, brain, assistant


def cards(hub):
    return [m for m in hub.of_type("guide")]


async def test_session_runs_without_claude_and_hides_its_card(running):  # noqa: F811
    class NoClaude(FakeBrain):
        async def reply(self, text):
            raise AssertionError("Claude was called during a guided session")
            yield ""

    session = Script(["say"])
    hub, brain, assistant = build(session, brain=NoClaude())
    brain.history = []
    running(assistant)
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("start the guide")
    await wait_for(lambda: hub.states()[-1:] == ["idle"] and "speaking" in hub.states())
    await wait_for(lambda: len(hub.of_type("speak")) == 2)
    assert brain.history == [] and brain.prompts == []
    assert session.said_ok is True
    assert cards(hub)[0]["text"] == "Read me" and cards(hub)[-1] == {"type": "guide", "hide": True}
    assert hub.guide is None  # a face that connects now sees no card
    assert [m["text"] for m in hub.of_type("transcript") if m["role"] == "assistant" and m["final"]] == [
        "Read this one.", "All done."]
    assert not any(m["role"] == "user" for m in hub.of_type("transcript"))


async def test_listen_hands_back_words_and_audio_and_shows_guide_detail(running):  # noqa: F811
    mic = FakeMic()
    session = Script([5.0])
    hub, _, assistant = build(session, mic, ["drop me at Kottawa"])
    running(assistant)
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("start the guide")
    await wait_for(lambda: hub.state == "listening")
    assert hub.of_type("state")[-1]["detail"] == "guide"
    mic.say(0.8, silence_after=0.6)
    await wait_for(lambda: session.heard)
    assert session.heard[0].text == "drop me at Kottawa"
    assert session.heard[0].audio is not None and session.heard[0].audio.size > 8000 and not session.heard[0].stopped


async def test_a_short_click_counts_as_silence(running):  # noqa: F811
    mic = FakeMic()
    session = Script([5.0])
    hub, _, assistant = build(session, mic, ["uh"])
    running(assistant)
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("start the guide")
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.3, silence_after=0.6)
    await wait_for(lambda: session.heard)
    assert session.heard[0] == Heard()


async def test_stop_while_listening_says_stopped_not_timed_out(running):  # noqa: F811
    mic = FakeMic()
    session = Script([5.0])
    hub, _, assistant = build(session, mic)
    running(assistant)
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("start the guide")
    await wait_for(lambda: hub.state == "listening")
    assistant.stop()
    await wait_for(lambda: session.heard)
    assert session.heard[0].stopped is True and session.heard[0].text == ""


async def test_nothing_said_in_time_is_empty_and_not_stopped(running):  # noqa: F811
    mic = FakeMic()
    session = Script([0.3])
    hub, _, assistant = build(session, mic)
    running(assistant)
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("start the guide")
    await wait_for(lambda: session.heard)
    assert session.heard[0] == Heard()
    await wait_for(lambda: hub.guide is None and hub.states()[-1] == "idle")


async def test_a_kill_switch_line_ends_the_session_and_still_runs(running):  # noqa: F811
    mic = FakeMic()
    session = Script([5.0, 5.0])
    hub, _, assistant = build(session, mic, ["emergency stop"])
    running(assistant)
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("start the guide")
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.8, silence_after=0.6)
    await wait_for(lambda: session.heard)
    assert session.heard[0].stopped is True and session.heard[0].event.text == "emergency stop"
    await wait_for(lambda: hub.paused)  # the kill switch ran after the session
    assert hub.guide is None


async def test_a_session_that_runs_too_long_is_ended_and_cleaned_up(running):  # noqa: F811
    session = Script([30.0], max_seconds=0.2)
    hub, _, assistant = build(session)  # no mic: listen answers at once, so wait inside the session instead

    async def slow(io):
        await io.show({"title": "T", "text": "x", "step": 1, "total": 1, "result": None})
        await asyncio.sleep(10)
        return "never"

    session.run = slow
    running(assistant)
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("start the guide")
    await wait_for(lambda: hub.of_type("guide") and hub.guide is None)
    assert hub.states()[-1] != "listening" and assistant._mode == "off"
    assert "never" not in [t for t in hub.of_type("transcript")]


async def test_a_session_that_crashes_says_so_and_hides_the_card(running):  # noqa: F811
    class Broken(Session):
        async def run(self, io):
            await io.show({"title": "T", "text": "x", "step": 1, "total": 1, "result": None})
            raise RuntimeError("boom")

    hub, _, assistant = build(Broken())
    running(assistant)
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("start the guide")
    await wait_for(lambda: len(hub.of_type("speak")) == 1)
    assert hub.of_type("speak")[0]["text"] == SKILL_FAILED
    assert hub.guide is None and cards(hub)[-1] == {"type": "guide", "hide": True}


async def test_ordinary_requests_are_untouched(running):  # noqa: F811
    hub, brain, assistant = build(Script([]))
    running(assistant)
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("what time is it")
    await wait_for(lambda: brain.prompts == ["what time is it"])
    assert cards(hub) == []


async def test_hub_keeps_the_last_card_for_a_face_that_reconnects():
    hub = RecordingHub()
    await hub.show_guide({"title": "T", "text": "line", "step": 1, "total": 2, "result": None})
    assert hub.guide["text"] == "line"
    assert hub.sent[-1] == {"type": "guide", "title": "T", "text": "line", "step": 1, "total": 2, "result": None}
    await hub.show_guide(None)
    assert hub.guide is None and hub.sent[-1] == {"type": "guide", "hide": True}


async def test_the_voice_lock_holds_back_a_session_above_safe(running):  # noqa: F811
    from arvex.tools import Tier
    from arvex.tools.policy import ToolPolicy

    session = Script(["say"])
    session.tier = Tier.CONFIRM
    brain = FakeBrain()
    brain.policy = ToolPolicy(voice_lock="all")
    hub, brain, assistant = build(session, brain=brain)
    running(assistant)
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("start the guide")
    await wait_for(lambda: hub.states()[-1:] == ["idle"] and "speaking" in hub.states())
    assert not hasattr(session, "said_ok") and cards(hub) == []  # never started
    said = [m["text"] for m in hub.of_type("transcript") if m["role"] == "assistant" and m["final"]]
    assert len(said) == 1 and "voice" in said[0].lower()


async def test_a_safe_session_ignores_the_voice_lock(running):  # noqa: F811
    from arvex.tools.policy import ToolPolicy

    session = Script(["say"])
    brain = FakeBrain()
    brain.policy = ToolPolicy(voice_lock="all")
    hub, brain, assistant = build(session, brain=brain)
    running(assistant)
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("start the guide")
    await wait_for(lambda: len(hub.of_type("speak")) == 2)
    assert session.said_ok is True
