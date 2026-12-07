"""ARVEX's own controls work for any wording (#572): Claude picks a control tool, the Assistant acts.

The fake Claude here picks the tool a real one should, so these tests check the wiring end to end:
a loose phrase the fixed commands miss reaches Claude, its tool call runs the same code as the
spoken command, and the result is what ARVEX says.
"""

import asyncio
from types import SimpleNamespace

import pytest

from arvex.assistant import SAID_INTERRUPTIONS_OFF, SAID_SLEEP, Assistant
from arvex.brain import Brain
from arvex.commands import (
    console_command,
    face_command,
    interruptions_command,
    memory_command,
    preset_command,
    sleep_command,
    voice_command,
)
from arvex.opening import OpeningSound, opening_command
from arvex.screens import ScreenPlan, screens_command
from arvex.selfstate import SelfState
from arvex.tools import ToolRegistry
from arvex.tools.controls import NOT_READY, ControlLink, SetFaceTool, control_tools
from arvex.tools.policy import Decision, ToolPolicy

from .fakes import FakeStream, FakeSynth, RecordingHub, tool_use

# (what the user says, the tool a good brain picks, its arguments). About thirty loose phrasings.
LOOSE = [
    ("Turn on the console", "console", {"action": "open"}),
    ("put the green text window up where I can see it", "console", {"action": "open"}),
    ("get rid of the log window", "console", {"action": "hide"}),
    ("I don't need to see your logs any more", "console", {"action": "hide"}),
    ("make the other screens go away", "set_screens", {"mode": "single"}),
    ("just stick to the middle monitor", "set_screens", {"mode": "single"}),
    ("light up every screen I've got", "set_screens", {"mode": "all"}),
    ("spread yourself across all my monitors", "set_screens", {"mode": "all"}),
    ("can you look different?", "set_face", {"face": "next"}),
    ("change the image, I mean the outer", "set_face", {"face": "next"}),
    ("I'm bored of how you look", "set_face", {"face": "next"}),
    ("show me the see-through one", "set_face", {"face": "hologram"}),
    ("go back to how you normally look", "set_face", {"face": "contour"}),
    ("be the one that looks like a real person", "set_face", {"face": "lifelike"}),
    ("the techy grid look please", "set_face", {"face": "jarvis"}),
    ("talk in a lower voice", "set_voice", {"voice": "heavy"}),
    ("sound a bit clearer", "set_voice", {"voice": "clear"}),
    ("give me the mixed voice", "set_voice", {"voice": "duo"}),
    ("speak like me", "set_voice", {"voice": "own"}),
    ("go back to sounding British", "set_voice", {"voice": "normal"}),
    ("I don't like this voice, try something else", "set_voice", {"voice": "next"}),
    ("be quiet for a bit, go rest", "sleep", {}),
    ("Leave.", "sleep", {}),
    ("leave me alone for now", "sleep", {}),
    ("that's all for today, off you go", "sleep", {}),
    ("stop interrupting me", "interruptions", {"on": False}),
    ("let me cut you off when I talk", "interruptions", {"on": True}),
    ("no music when you start up", "opening_music", {"choice": "off"}),
    ("pick a different tune for when you boot", "opening_music", {"choice": "next"}),
    ("let me see what you know about me on screen", "memory_page", {"open": True}),
    ("put the memories away", "memory_page", {"open": False}),
]

# Questions and other topics: no fixed command may fire, and the brain picks no tool.
NOT_CONTROLS = [
    "is the console on?",
    "what face are you showing?",
    "how many screens do I have?",
    "play some music",
    "change the song",
    "I'm going to sleep now",
    "remind me to go to sleep at eleven",
    "show me a picture of a cat",
    "my voice is a bit hoarse today",
    "open YouTube on the other screen",
    "what's the weather in Melbourne?",
]

FIXED = (console_command, face_command, interruptions_command, memory_command, preset_command, sleep_command,
         voice_command, screens_command, opening_command)


class ChoosingClient:
    """A fake Claude that picks the scripted tool for the user's words, then says the tool's result."""

    def __init__(self, choices: dict[str, tuple[str, dict]]) -> None:
        self.choices = choices
        self.requests: list[dict] = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))

    def _stream(self, **params):
        self.requests.append(params)
        last = params["messages"][-1]["content"]
        if isinstance(last, list):  # the tool result came back: say it
            return FakeStream([last[0]["content"]])
        said = last.rsplit("] ", 1)[-1]
        choice = self.choices.get(said)
        if choice is None:
            return FakeStream(["Happy to help."])
        name, args = choice
        return FakeStream([], stop_reason="tool_use", content=[tool_use("t1", name, **args)])


class FakeScreens:
    def __init__(self) -> None:
        self.mode = "all"
        self.all = True
        self.plan = ScreenPlan(None, ())
        self.changes: list[str] = []

    def change(self, mode: str) -> str:
        self.changes.append(mode)
        self.mode = mode
        return "Back to one screen." if mode == "single" else "All screens on."

    def close(self) -> None:
        pass

    def start(self) -> None:
        pass


class FakeConsole:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def open(self) -> str:
        self.calls.append("open")
        return "Console on screen 4."

    def hide(self) -> str:
        self.calls.append("hide")
        return "Console hidden."


class VoiceSynth(FakeSynth):
    engine = "edge"

    def __init__(self) -> None:
        super().__init__()
        self.voices: list[str] = []

    def use(self, engine: str) -> bool:
        self.voices.append(engine)
        self.engine = engine
        return True

    def use_preset(self, request: str):
        self.voices.append(request)
        self.engine = "edge"
        return SimpleNamespace(name=request.title())


class FakeMemory:
    def take_forget_all(self) -> bool:
        return False


def build(tmp_path, choices):
    link = ControlLink()
    tools = ToolRegistry()
    for tool in control_tools(link):
        tools.register(tool)
    state = SelfState()
    client = ChoosingClient(choices)
    brain = Brain(client, model="test", tools=tools, self_state=state, tool_filler_delay=5.0)
    hub, synth, screens, console = RecordingHub(), VoiceSynth(), FakeScreens(), FakeConsole()
    opening = OpeningSound(tmp_path, "abyss", tmp_path / "opening.json")
    assistant = Assistant(hub, brain, synth, follow_up_seconds=0, screens=screens, console=console,
                          opening=opening, memory=FakeMemory(), self_state=state, controls=link)
    return SimpleNamespace(assistant=assistant, client=client, hub=hub, synth=synth, screens=screens,
                           console=console, opening=opening, state=state)


async def reply(assistant, text: str) -> str:
    return "".join([part async for part in assistant._reply(text)])


def effect(env, name: str, args: dict):
    """What the control changed, to compare with what was asked for."""
    if name == "console":
        return env.console.calls[-1:] == [args["action"]]
    if name == "set_screens":
        return env.screens.changes[-1:] == [args["mode"]]
    if name == "set_face":
        return {"type": "face", "face": args["face"]} in env.hub.sent
    if name == "set_voice":
        want = {"own": "clone", "normal": "edge"}.get(args["voice"], args["voice"])
        return env.synth.voices[-1:] == [want]
    if name == "sleep":
        return env.assistant._sleep_requested
    if name == "interruptions":
        return env.assistant.barge_in is args["on"] and env.state.barge_in is args["on"]
    if name == "opening_music":
        return env.opening.enabled is (args["choice"] != "off")
    if name == "memory_page":
        return {"type": "panel", "name": "memory", "open": args["open"]} in env.hub.sent
    raise AssertionError(name)


@pytest.mark.parametrize("text,name,args", LOOSE, ids=[t for t, _, _ in LOOSE])
async def test_loose_wording_controls_arvex(tmp_path, text, name, args):
    env = build(tmp_path, {text: (name, args)})
    if name == "opening_music" and args["choice"] == "on":
        env.opening.enabled = False
    said = await reply(env.assistant, text)

    assert said and "can't" not in said.lower()
    assert effect(env, name, args), f"{text!r} did not run {name} {args}"


@pytest.mark.parametrize("text", NOT_CONTROLS)
async def test_questions_and_other_topics_change_nothing(tmp_path, text):
    assert all(match(text) in (None, False) for match in FIXED), "a fixed command fired"
    env = build(tmp_path, {})
    said = await reply(env.assistant, text)

    assert said == "Happy to help."
    assert len(env.client.requests) == 1  # Claude answered without a tool
    assert not env.console.calls and not env.screens.changes and not env.synth.voices
    assert not env.hub.of_type("face") and not env.hub.of_type("panel")
    assert not env.assistant._sleep_requested and env.assistant.barge_in


async def test_every_control_tool_is_offered_to_claude(tmp_path):
    env = build(tmp_path, {})
    await reply(env.assistant, "hello")
    offered = {t["name"] for t in env.client.requests[0]["tools"]}
    assert offered >= {"set_face", "set_voice", "set_screens", "console", "sleep", "interruptions",
                       "opening_music", "memory_page"}


def test_control_tools_are_safe_and_trusted():
    policy = ToolPolicy()
    for tool in control_tools(ControlLink()):
        assert policy.decide(tool) == (Decision.ALLOW, "safe")
        assert tool.untrusted is False


async def test_sleep_by_tool_sleeps_after_the_reply(tmp_path):
    env = build(tmp_path, {"go rest": ("sleep", {})})
    task = asyncio.create_task(env.assistant.run())
    try:
        env.assistant.ask("go rest")
        for _ in range(300):
            if env.hub.states()[-1:] == ["sleeping"]:
                break
            await asyncio.sleep(0.01)
        assert env.hub.states()[-1:] == ["sleeping"]
        spoken = [m["text"] for m in env.hub.of_type("transcript") if m["role"] == "assistant" and m["final"]]
        assert spoken[-1] == SAID_SLEEP
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_the_fast_path_still_skips_claude(tmp_path):
    env = build(tmp_path, {})
    assert await reply(env.assistant, "turn interruptions off") == SAID_INTERRUPTIONS_OFF
    assert env.client.requests == []


async def test_self_state_tells_claude_about_the_console_and_screens(tmp_path):
    env = build(tmp_path, {"Turn on the console": ("console", {"action": "open"}),
                           "make the other screens go away": ("set_screens", {"mode": "single"})})
    await reply(env.assistant, "Turn on the console")
    await reply(env.assistant, "make the other screens go away")
    await reply(env.assistant, "is the console on?")
    block = env.client.requests[-1]["messages"][-1]["content"]
    assert "Console: open, full screen." in block
    assert "Screens: just the face screen." in block


async def test_a_tool_before_the_assistant_exists_says_it_is_not_ready():
    result = await SetFaceTool(ControlLink()).run({"face": "next"}, SimpleNamespace(cancelled=asyncio.Event()))
    assert result.text == NOT_READY and not result.ok


def test_the_prompt_never_lets_arvex_deny_its_own_controls():
    prompt = Brain(None, model="test").system
    assert "Never say you can't change your own face, voice, screens, console, sleep" in prompt
    assert "Jarvis)" not in prompt  # the face is called wireframe out loud


async def test_a_preset_after_the_cloned_voice_tells_claude_the_engine(tmp_path):
    env = build(tmp_path, {"speak like me": ("set_voice", {"voice": "own"}),
                           "talk in a lower voice": ("set_voice", {"voice": "heavy"})})
    await reply(env.assistant, "speak like me")
    assert env.state.engine == "clone"
    await reply(env.assistant, "talk in a lower voice")
    assert env.state.engine == "edge"


async def test_a_sleep_reply_cut_off_does_not_sleep(tmp_path):
    env = build(tmp_path, {"go rest": ("sleep", {})})
    env.hub.hold = True  # the reply keeps playing until it is stopped
    task = asyncio.create_task(env.assistant.run())
    try:
        env.assistant.ask("go rest")
        for _ in range(300):
            if env.hub.of_type("speak"):
                break
            await asyncio.sleep(0.01)
        assert env.hub.of_type("speak"), "the sleep reply never started"
        env.assistant.stop()
        for _ in range(300):
            if env.hub.states()[-1:] == ["idle"]:
                break
            await asyncio.sleep(0.01)
        env.hub.hold = False
        env.assistant.ask("hello")
        for _ in range(300):
            if len(env.client.requests) >= 3 and env.hub.states()[-1:] == ["idle"]:
                break
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.05)
        assert len(env.client.requests) >= 3, "the next question never reached Claude"
        assert "sleeping" not in env.hub.states()
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
