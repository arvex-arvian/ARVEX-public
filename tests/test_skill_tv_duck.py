"""The TV duck's voice commands and its place in the turn (#85): fakes only, no mic, speakers or Windows."""

import asyncio
import threading

import pytest

from arvex.assistant import Assistant
from arvex.selfstate import SelfState
from arvex.skills import SkillContext, discover
from arvex.skills.tv_duck import (
    SAID_ALREADY_OFF,
    SAID_ALREADY_ON,
    SAID_ASK_OFF,
    SAID_ASK_ON,
    SAID_OFF,
    SAID_ON,
    TvDuckSkill,
    tv_duck_command,
)
from arvex.tvduck import SAVED_FILE, TvDuck

from .fakes import FakeBrain, FakeMic, FakeSynth, FakeTranscriber, RecordingHub
from .test_assistant import FAST_VAD, running, wait_for  # noqa: F401  (running is a fixture)
from .test_tvduck import FakeProbe, FakeVolumes


@pytest.mark.parametrize("text", [
    "stop lowering the sound when I talk", "Arvex, stop lowering the sound when I talk.",
    "don't turn the sound down when I talk", "leave the volume alone when I talk to you",
    "keep the TV up while we talk", "stop ducking the sound when I speak", "do not lower the film while we talk",
])
def test_off_phrases(text):
    assert tv_duck_command(text) == "off"


@pytest.mark.parametrize("text", [
    "lower the sound when I talk", "turn the sound down when I talk to you", "turn the TV down while we talk",
    "start lowering the volume when I speak", "duck the sound when I talk", "please turn down the music when I talk",
    "can you lower the sound when I say Arvex",
])
def test_on_phrases(text):
    assert tv_duck_command(text) == "on"


@pytest.mark.parametrize("text", [
    "are you lowering the sound?", "Arvex, are you lowering the sound when I talk?",
    "do you turn the sound down when I talk", "is lowering the sound on",
])
def test_ask_phrases(text):
    assert tv_duck_command(text) == "ask"


@pytest.mark.parametrize("text", [
    "turn the sound down", "lower the volume", "volume 20", "why did my film go quiet",
    "I talk too loud when the TV is on", "stop", "Arvex, stop", "turn the volume up when I talk",
    "lower the sound when I talk and then open Chrome and play some music for me please",
    "what happens when I talk", "remind me to lower the sound when I talk to Sam", "",
])
def test_near_misses_are_left_for_other_commands_and_claude(text):
    assert tv_duck_command(text) is None


def test_the_skill_is_found_and_set_up_from_the_settings(tmp_path, monkeypatch):
    assert TvDuckSkill in discover()
    monkeypatch.setenv("ARVEX_TV_DUCK", "off")
    monkeypatch.setenv("ARVEX_TV_DUCK_PERCENT", "35")
    skill = TvDuckSkill()

    class Settings:
        db_path = tmp_path / "arvex.db"

    assert skill.setup(SkillContext(settings=Settings())) is True
    assert skill.duck.on is False and skill.duck.level == 0.35 and skill.duck.saved_path == tmp_path / SAVED_FILE


def test_a_bad_percent_falls_back_to_the_default(monkeypatch):
    monkeypatch.setenv("ARVEX_TV_DUCK_PERCENT", "loud")
    skill = TvDuckSkill()
    assert skill.setup(SkillContext()) is True and skill.duck.level == 0.2


async def test_voice_toggle_says_its_line_persists_and_updates_self_state(tmp_path):
    path = tmp_path / SAVED_FILE
    skill = TvDuckSkill(TvDuck(FakeVolumes(), None, path))
    state = SelfState()
    ctx = SkillContext(assistant=type("A", (), {"self_state": state})())

    assert await skill.run(ctx, "on") == SAID_ALREADY_ON
    assert await skill.run(ctx, "ask") == SAID_ASK_ON
    assert await skill.run(ctx, "off") == SAID_OFF
    assert state.tv_duck is False and "Lowering the sound while we talk: off." in state.lines()
    assert await skill.run(ctx, "off") == SAID_ALREADY_OFF
    assert await skill.run(ctx, "ask") == SAID_ASK_OFF
    assert TvDuck(FakeVolumes(), None, path, default_on=True).on is False  # after a restart
    assert await skill.run(ctx, "on") == SAID_ON and state.tv_duck is True


def test_self_state_leaves_the_line_out_when_the_skill_is_missing():
    assert not any("Lowering the sound" in line for line in SelfState().lines())


# --- in the turn -----------------------------------------------------------------------------


def _assistant(vols, probe=None, stt=("What time is it?",), brain=None, self_state=None, path=None, **kw):
    duck = TvDuck(vols, probe or FakeProbe(True), path)
    hub, mic = RecordingHub(), FakeMic()
    assistant = Assistant(hub, brain or FakeBrain("It's twenty past nine."), FakeSynth(), FakeTranscriber(list(stt)),
                          mic, segmenter_config=FAST_VAD, skills=[TvDuckSkill(duck)], self_state=self_state, **kw)
    return assistant, hub, mic, duck


async def test_hotkey_turn_ducks_while_playing_and_puts_it_back_after(running):  # noqa: F811
    thinking = threading.Event()

    class Late(FakeVolumes):  # a slow Windows PC: the duck lands after the face says "thinking" (#2265)
        def set(self, key, level):
            if round(level, 2) == 0.2:
                thinking.wait(3)
            super().set(key, level)

    vols = Late({"chrome.exe:1": (0.85, False)})
    state = SelfState()
    assistant, hub, mic, duck = _assistant(vols, self_state=state, follow_up_seconds=0)
    assert state.tv_duck is True
    seen_while_thinking = []
    real = hub.set_state

    async def spy(s, detail=""):
        if s == "thinking":  # the duck runs in a worker thread: wait for it here, the turn can't end meanwhile
            thinking.set()
            await wait_for(lambda: round(vols.apps["chrome.exe:1"][0], 2) == 0.2)
            seen_while_thinking.append(vols.apps["chrome.exe:1"][0])
        return await real(s, detail)

    hub.set_state = spy
    running(assistant)
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: hub.states()[-1] == "idle" and "speaking" in hub.states())
    await wait_for(lambda: len(vols.calls) == 2)

    assert seen_while_thinking and round(seen_while_thinking[0], 2) == 0.2
    assert vols.calls == [("chrome.exe:1", 0.2), ("chrome.exe:1", 0.85)]


async def test_typed_asks_never_duck(running):  # noqa: F811
    vols = FakeVolumes({"chrome.exe:1": (0.85, False)})
    assistant, hub, _, _ = _assistant(vols, follow_up_seconds=0)
    running(assistant)
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("What time is it?")
    await wait_for(lambda: hub.states()[-1] == "idle" and "speaking" in hub.states())
    assert vols.calls == []


async def test_nothing_playing_leaves_the_volume_alone(running):  # noqa: F811
    vols = FakeVolumes({"chrome.exe:1": (0.85, False)})
    assistant, hub, mic, _ = _assistant(vols, probe=FakeProbe(None), follow_up_seconds=0)
    running(assistant)
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: hub.states()[-1] == "idle" and "speaking" in hub.states())
    assert vols.calls == []


async def test_a_slow_duck_never_delays_listening(running):  # noqa: F811
    release = threading.Event()

    class Hung(FakeVolumes):
        def others(self):
            release.wait(5)
            return super().others()

    vols = Hung({"chrome.exe:1": (0.85, False)})
    assistant, hub, mic, _ = _assistant(vols, follow_up_seconds=0)
    running(assistant)
    try:
        await wait_for(lambda: hub.states() == ["idle"])
        assistant.trigger()
        await wait_for(lambda: hub.state == "listening", timeout=0.5)  # while the duck is still stuck
        assert vols.calls == []
    finally:
        release.set()


async def test_a_failed_turn_still_puts_the_sound_back(running):  # noqa: F811
    vols = FakeVolumes({"chrome.exe:1": (0.85, False)})
    assistant, hub, mic, _ = _assistant(vols, follow_up_seconds=0)
    real = hub.set_state

    async def broken(s, detail=""):
        if s == "thinking":
            raise RuntimeError("face went away")
        return await real(s, detail)

    hub.set_state = broken
    running(assistant)
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: hub.of_type("error"))
    await wait_for(lambda: vols.calls[-1:] == [("chrome.exe:1", 0.85)])


async def test_stopping_arvex_mid_turn_puts_the_sound_back():
    vols = FakeVolumes({"chrome.exe:1": (0.85, False)})
    assistant, hub, mic, _ = _assistant(vols, follow_up_seconds=0)
    task = asyncio.create_task(assistant.run())
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening" and vols.calls == [("chrome.exe:1", 0.2)])
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert vols.calls[-1] == ("chrome.exe:1", 0.85)


async def test_a_hotkey_cut_in_keeps_the_duck_for_the_next_turn(running, monkeypatch):  # noqa: F811
    monkeypatch.setattr("arvex.assistant.UNMUTE_GUARD_SECONDS", 0.0)  # the fake mic has no speakers' tail
    vols = FakeVolumes({"chrome.exe:1": (0.85, False)})
    brain = FakeBrain("Once upon a time there was a fox. It ran far away. The end.")
    assistant, hub, mic, _ = _assistant(vols, stt=["Tell me a story.", "What time is it?"], brain=brain,
                                        follow_up_seconds=0, barge_in=False)
    hub.hold = True  # the clip keeps playing until it is stopped
    running(assistant)
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: hub.state == "speaking")
    hub.hold = False
    assistant.trigger()  # cut in with the hotkey
    await wait_for(lambda: hub.of_type("stop_audio") and hub.state == "listening")
    assert vols.calls == [("chrome.exe:1", 0.2)]  # not put back between the two turns
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: len(brain.prompts) == 2 and hub.state == "idle")
    await wait_for(lambda: len(vols.calls) == 2)
    assert vols.calls == [("chrome.exe:1", 0.2), ("chrome.exe:1", 0.85)]


async def test_going_to_sleep_puts_the_sound_back_before_waiting_for_the_wake(running):  # noqa: F811
    vols = FakeVolumes({"chrome.exe:1": (0.85, False)})
    assistant, hub, mic, _ = _assistant(vols, stt=["go to sleep"], follow_up_seconds=0)
    running(assistant)
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: hub.state == "sleeping")
    await wait_for(lambda: vols.calls == [("chrome.exe:1", 0.2), ("chrome.exe:1", 0.85)])


async def test_start_up_puts_back_what_a_crash_left_turned_down(tmp_path):
    path = tmp_path / SAVED_FILE
    TvDuck(FakeVolumes({"chrome.exe:1": (0.85, False)}), FakeProbe(True), path).duck()  # then killed
    vols = FakeVolumes({"chrome.exe:9": (0.2, False)})
    assistant, hub, _, _ = _assistant(vols, probe=FakeProbe(None), path=path)
    task = asyncio.create_task(assistant.run())
    try:
        await wait_for(lambda: vols.calls == [("chrome.exe:9", 0.85)])
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_the_voice_command_is_answered_without_claude(running):  # noqa: F811
    vols = FakeVolumes()
    brain = FakeBrain("should not be asked")
    assistant, hub, _, duck = _assistant(vols, brain=brain, follow_up_seconds=0)
    running(assistant)
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("Arvex, stop lowering the sound when I talk")
    await wait_for(lambda: duck.on is False and hub.state == "idle" and "speaking" in hub.states())
    assistant.ask("Arvex, are you lowering the sound?")  # question-shaped, still never goes to Claude
    spoken = lambda: " ".join(assistant.synthesizer.texts)  # noqa: E731  (spoken a sentence at a time)
    await wait_for(lambda: SAID_ASK_OFF in spoken() and hub.state == "idle")
    assert brain.prompts == []
    assert SAID_OFF in spoken()
