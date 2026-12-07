"""#50: the local brain may call a few safe tools, checked strictly, repaired once, and never a wrong action.

A fake provider plays the local model; no live model, network or Claude call in any test."""

import datetime as dt
import json

import pytest

from arvex import local_tools, router, sources
from arvex.brain import (
    BACKUP_TOOLS_PROMPT,
    SAID_LOCAL_CANT,
    SAID_LOCAL_PAUSED,
    SAID_NO_KEY,
    TOOL_DECLINED,
    Brain,
    _check_args,
)
from arvex.lists import ListBook, ListError
from arvex.local_persona import MAX_CHARS, local_prompt
from arvex.pause import ToolPause
from arvex.providers import FREE_CLOUD, ProviderError
from arvex.skills.brain_sources import (
    SAID_TOOLS_ALREADY_ON,
    SAID_TOOLS_OFF,
    SAID_TOOLS_ON,
    BrainSourcesSkill,
    sources_command,
)
from arvex.sources import SourceSwitches
from arvex.store import Store
from arvex.tools import Tool, ToolRegistry, ToolResult
from arvex.tools.about import AboutArvexTool
from arvex.tools.controls import ControlLink, SetFaceTool, SetVoiceTool, SleepTool
from arvex.tools.lists import ListsTool
from arvex.tools.weather import UNREACHABLE, Forecast, WeatherTool

from .fakes import FakeClient
from .test_providers import FakeProvider

NOW = dt.datetime(2026, 11, 9, 9, 30)


def call(tool, **args):
    return json.dumps({"tool": tool, "args": args})


class Target:
    def __init__(self):
        self.faces, self.voices, self.slept = [], [], 0

    async def control_face(self, design):
        self.faces.append(design)
        return f"Face changed to {design}."

    async def control_voice(self, choice):
        self.voices.append(choice)
        return f"Voice changed to {choice}."

    async def control_sleep(self):
        self.slept += 1
        return "Going to sleep."


class Weather(WeatherTool):
    def __init__(self, offline=False):
        super().__init__("Melbourne")
        self.cities, self.offline = [], offline

    async def forecast(self, city):
        self.cities.append(city)
        if self.offline:
            from arvex.tools.weather import WeatherUnreachable

            raise WeatherUnreachable()
        return Forecast("Melbourne, Australia", 21, "partly cloudy", 24, 13)


class EmailRead(Tool):
    """A private tool that is registered and SAFE, but never offered to a local brain."""

    name = "email_read"
    description = "Read the inbox."
    untrusted = True

    def __init__(self):
        self.runs = 0

    async def run(self, args, ctx):
        self.runs += 1
        return ToolResult("3 new mails.")


class World:
    def __init__(self, store):
        self.target = Target()
        link = ControlLink()
        link.target = self.target
        self.book = ListBook(store)
        self.weather = Weather()
        self.email = EmailRead()
        self.asked = []
        self.answer = True
        self.registry = ToolRegistry()
        for tool in (self.weather, ListsTool(self.book), SetFaceTool(link), SetVoiceTool(link), SleepTool(link),
                     AboutArvexTool(), self.email):
            self.registry.register(tool)

    async def confirm(self, tool, args, tier):
        self.asked.append(tool.name)
        return self.answer

    def items(self, name="shopping"):
        try:
            return [i.text for i in self.book.items(name)[1]]
        except ListError:  # no list yet
            return []

    def brain(self, *replies, client=None, local_first=True, backup=None, **kw):
        self.local = backup or FakeProvider(*replies)
        self.client = client if client is not None else FakeClient([["Claude here."]])
        return Brain(self.client or None, model="m", backup=self.local, local_first=local_first,
                     tools=self.registry, confirm=self.confirm, **kw)


@pytest.fixture
def world(tmp_path):
    with Store(tmp_path / "arvex.db") as store:
        yield World(store)


@pytest.fixture
def tools_on():
    sources.switches().set_local_tools(True)


async def say(brain, text, **kw):
    return "".join([p async for p in brain.reply(text, now=NOW, **kw)]).strip()


# ---------------------------------------------------------------- right calls run


async def test_add_to_the_shopping_list_runs_locally_with_no_claude_credit(world, tools_on):
    brain = world.brain(call("lists", action="add", list="shopping", items=["eggs"]), "Eggs are on the list, sir.")
    assert await say(brain, "add eggs to the shopping list") == "Eggs are on the list, sir."
    assert world.items() == ["eggs"]
    assert world.client.requests == []
    assert brain.turns_by_brain == {"local": 1, "claude": 0}
    assert brain.history[-1] == {"role": "assistant", "content": "Eggs are on the list, sir."}
    system = world.local.calls[0][0]
    assert "- lists:" in system and "email_read" not in system


async def test_weather_result_goes_back_as_untrusted_data(world, tools_on):
    brain = world.brain(call("get_weather"), "Twenty-one degrees and partly cloudy.")
    assert await say(brain, "what's the weather tomorrow?") == "Twenty-one degrees and partly cloudy."
    assert world.weather.cities == ["Melbourne"]
    words_request = world.local.calls[1][1][-1]["content"]
    assert '<untrusted_content source="get_weather">' in words_request
    assert brain.last_reply_tainted


async def test_two_trusted_calls_both_run(world, tools_on):
    reply = json.dumps([{"tool": "set_face", "args": {"face": "hologram"}},
                        {"tool": "set_voice", "args": {"voice": "heavy"}}])
    brain = world.brain(reply, "Done, sir.")
    assert await say(brain, "change your face to hologram and your voice to heavy") == "Done, sir."
    assert (world.target.faces, world.target.voices) == (["hologram"], ["heavy"])
    assert world.asked == []


async def test_every_call_goes_through_the_gate_as_the_local_brain(world, tools_on, monkeypatch):
    brain = world.brain(call("sleep"), "Goodnight.")
    seen = []
    real = brain.run_tool

    async def spy(name, args, **kw):
        seen.append((name, kw["proposer"]))
        return await real(name, args, **kw)

    monkeypatch.setattr(brain, "run_tool", spy)
    assert await say(brain, "go to sleep") == "Goodnight."
    assert seen == [("sleep", "local")] and world.target.slept == 1


async def test_a_call_after_the_weather_needs_a_spoken_yes(world, tools_on):
    """get_weather read outside text, so the second call is raised from SAFE to CONFIRM by the taint bump."""
    reply = json.dumps([{"tool": "get_weather", "args": {}},
                        {"tool": "lists", "args": {"action": "add", "list": "shopping", "items": ["umbrella"]}}])
    world.answer = False
    brain = world.brain(reply, "It's twenty-one degrees.")
    said = await say(brain, "check the weather and add umbrella to my list")
    assert world.asked == ["lists"] and world.items() == []
    assert said.startswith("It's twenty-one degrees.") and any(said.endswith(p) for p in TOOL_DECLINED)
    assert world.client.requests == []  # a tool ran: never handed to Claude


# ---------------------------------------------------------------- almost-calls are cleaned up once


@pytest.mark.parametrize("reply", [
    '```json\n{"tool": "set_face", "args": {"face": "jarvis"}}\n```',
    "{'tool': 'set_face', 'args': {'face': 'jarvis'}}",
    '{"tool": "set_face", "args": {"face": "jarvis"},}',
    'Sure! ```{"tool": "set_face", "args": {"face": "jarvis"}}```',
    '{"name": "set_face", "arguments": {"face": "jarvis"}}',
])
async def test_almost_calls_run_without_a_repair(world, tools_on, reply):
    brain = world.brain(reply, "Wireframe it is.")
    assert await say(brain, "change your face to jarvis") == "Wireframe it is."
    assert world.target.faces == ["jarvis"]
    assert len(world.local.calls) == 2  # the proposal and the words, no repair


# ---------------------------------------------------------------- wrong calls never run


@pytest.mark.parametrize("bad, why", [
    (call("order_pizza", size="large"), "there is no tool called 'order_pizza'"),
    (call("email_read"), "there is no tool called 'email_read'"),
    (call("set_face", face="purple"), "'face' must be one of"),
    (call("set_face", face="hologram", colour="red"), "unknown argument 'colour'"),
    (call("set_face"), "missing 'face'"),
    (call("lists", action="add", items=[1, 2]), "each of 'items' should be string"),
    (call("lists", action="add"), "add needs 'items'"),
    (call("about_arvex", topic="code"), "'topic' must be one of"),
    (json.dumps([{"tool": "sleep", "args": {}}] * 3), "at most 2 calls"),
    ('{"tool": "set_face", "args": {"face": ', "not valid JSON"),
    ('{"tool": "set_face", "args": {}, "why": "asked"}', 'only "tool" and "args"'),
])
async def test_a_bad_call_goes_back_once_then_claude_answers_and_nothing_runs(world, tools_on, bad, why):
    brain = world.brain(bad, bad)
    assert await say(brain, "change your face please") == "Claude here."
    repair = world.local.calls[1][1][-1]["content"]
    assert repair.startswith("Error: ") and why in repair and repair.endswith("or PASS.")
    assert len(world.local.calls) == 2  # one repair try only
    assert (world.target.faces, world.target.slept, world.email.runs, world.items()) == ([], 0, 0, [])
    assert len(world.client.requests) == 1


async def test_the_repair_path_runs_the_corrected_call(world, tools_on):
    brain = world.brain(call("set_face", face="holo"), call("set_face", face="hologram"), "Hologram on.")
    assert await say(brain, "change your face to the holo one") == "Hologram on."
    assert world.target.faces == ["hologram"] and world.client.requests == []


async def test_a_pair_is_never_half_run(world, tools_on):
    reply = json.dumps([{"tool": "set_face", "args": {"face": "hologram"}}, {"tool": "rm_rf", "args": {}}])
    brain = world.brain(reply, "PASS")
    assert await say(brain, "change your face") == "Claude here."
    assert world.target.faces == []


async def test_a_slow_repair_hands_over_with_nothing_run(world, tools_on, monkeypatch):
    class SlowRepair(FakeProvider):
        async def stream(self, system, messages, max_tokens=1024):
            if len(self.calls) == 1:
                import asyncio

                await asyncio.sleep(5)
            async for piece in super().stream(system, messages, max_tokens):
                yield piece

    monkeypatch.setattr(router, "seconds", lambda: 0.05)
    brain = world.brain(backup=SlowRepair(call("set_face", face="pink"), call("set_face", face="hologram")))
    assert await say(brain, "change your face") == "Claude here."
    assert world.target.faces == []


# ---------------------------------------------------------------- after a tool ran, never Claude


async def test_no_handover_once_a_tool_ran_even_if_the_words_fail(world, tools_on):
    class WordsFail(FakeProvider):
        async def stream(self, system, messages, max_tokens=1024):
            if self.calls:
                self.calls.append((system, messages))
                raise ProviderError("down")
            async for piece in super().stream(system, messages, max_tokens):
                yield piece

    brain = world.brain(backup=WordsFail(call("lists", action="add", list="shopping", items=["eggs"])))
    said = await say(brain, "add eggs to the shopping list")
    assert said.startswith("Added eggs to the shopping list.")  # the tool's own words
    assert world.items() == ["eggs"] and world.client.requests == []


async def test_slow_words_after_a_tool_ran_give_the_tools_own_text(world, tools_on, monkeypatch):
    class SlowWords(FakeProvider):
        async def stream(self, system, messages, max_tokens=1024):
            if self.calls:
                import asyncio

                await asyncio.sleep(5)
            async for piece in super().stream(system, messages, max_tokens):
                yield piece

    monkeypatch.setattr(router, "seconds", lambda: 0.05)
    brain = world.brain(backup=SlowWords(call("set_face", face="hologram"), "Hologram it is."))
    assert await say(brain, "change your face to hologram") == "Face changed to hologram."
    assert world.target.faces == ["hologram"] and world.client.requests == []


async def test_the_words_call_fits_the_local_context(world, tools_on, monkeypatch):
    monkeypatch.setenv("ARVEX_LOCAL_CONTEXT", "2048")
    long_call = '{"tool": "set_face",' + " " * 2500 + '"args": {"face": "hologram"}}'  # a rambling but valid call
    brain = world.brain(long_call, "Hologram it is.")
    for n in range(6):
        brain.history += [{"role": "user", "content": f"question {n} " + "x" * 700},
                          {"role": "assistant", "content": f"answer {n} " + "y" * 700}]
    assert await say(brain, "change your face to hologram") == "Hologram it is."
    first, (system, words) = world.local.calls[0][1], world.local.calls[1]
    assert sum(len(m["content"]) for m in words) <= 2048 * 3 - len(system) - 120 * 3
    assert words[0]["role"] == "user" and words[-3]["content"] == "change your face to hologram"
    assert len(words) < len(first) + 2  # older turns were dropped to make room


def test_follow_up_drops_the_oldest_turns_first(monkeypatch):
    monkeypatch.setenv("ARVEX_LOCAL_CONTEXT", "1024")  # 3072 chars, 360 kept for the reply, 1000 for `extra`
    turns = [{"role": r, "content": c * 800} for r, c in (("user", "a"), ("assistant", "b"), ("user", "c"),
                                                         ("assistant", "d"))]
    question = {"role": "user", "content": "q" * 100}
    extra = [{"role": "user", "content": "e" * 1000}]
    assert local_tools.follow_up("", [*turns, question], extra, 120) == [*turns[2:], question, *extra]


def test_follow_up_always_keeps_the_question(monkeypatch):
    monkeypatch.setenv("ARVEX_LOCAL_CONTEXT", "1024")
    question = {"role": "user", "content": "q" * 5000}
    extra = [{"role": "user", "content": "ask"}]
    old = [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}]
    assert local_tools.follow_up("", [*old, question], extra, 120) == [question, *extra]


async def test_a_call_in_the_words_is_never_run(world, tools_on):
    brain = world.brain(call("set_face", face="hologram"), call("sleep"))
    assert await say(brain, "change your face to hologram") == "Face changed to hologram."
    assert world.target.slept == 0


async def test_a_failing_tool_gets_a_plain_line_not_claude(world, tools_on):
    world.weather.offline = True
    brain = world.brain(call("get_weather"), "I can't reach the weather right now.")
    assert await say(brain, "what's the weather?") == "I can't reach the weather right now."
    assert world.client.requests == []
    assert UNREACHABLE[:20] in world.local.calls[1][1][-1]["content"]


async def test_paused_tools_get_the_pause_line_not_claude(world, tools_on):
    pause = ToolPause()
    pause.paused = True
    brain = world.brain(call("sleep"), pause=pause)
    assert await say(brain, "go to sleep") == SAID_LOCAL_PAUSED
    assert world.target.slept == 0 and world.client.requests == []


# ---------------------------------------------------------------- backup mode


async def test_backup_with_no_key_runs_a_checked_call(world, tools_on):
    brain = world.brain(call("set_face", face="lifelike"), "Lifelike it is.", client=False, local_first=False)
    assert await say(brain, "change your face to lifelike") == "Lifelike it is."
    assert world.target.faces == ["lifelike"]


async def test_backup_still_streams_plain_answers(world, tools_on):
    brain = world.brain("Paris, of course.", client=False, local_first=False)
    pieces = [p async for p in brain.reply("capital of France?", now=NOW)]
    assert len(pieces) > 1 and "".join(pieces).strip() == "Paris, of course."


async def test_backup_says_it_cant_when_the_call_cant_be_fixed(world, tools_on):
    brain = world.brain(call("shutdown_pc"), call("shutdown_pc"), client=False, local_first=False)
    assert await say(brain, "shut down the PC") == SAID_LOCAL_CANT
    assert brain.history == []


async def test_backup_failing_mid_call_runs_nothing_and_says_nothing_of_the_call(world, tools_on):
    class FailsMidCall(FakeProvider):
        async def stream(self, system, messages, max_tokens=1024):
            self.calls.append((system, messages))
            yield '{"tool": "sleep",'
            raise ProviderError("down")

    brain = world.brain(client=False, local_first=False, backup=FailsMidCall())
    assert await say(brain, "go to sleep") == SAID_NO_KEY  # the usual refusal, never the half call
    assert world.target.slept == 0 and len(world.local.calls) == 1 and brain.history == []


async def test_a_free_cloud_backup_never_gets_tools(world, tools_on):
    cloud = FakeProvider(call("set_face", face="hologram"), kind=FREE_CLOUD, private_ok=False)
    brain = world.brain(client=False, local_first=False, backup=cloud)
    await say(brain, "change your face")
    assert "- set_face:" not in cloud.calls[0][0] and world.target.faces == []


async def test_off_by_default(world):
    brain = world.brain("PASS")
    assert await say(brain, "add eggs to the shopping list") == "Claude here."
    assert "- lists:" not in world.local.calls[0][0] and world.items() == []
    assert router.route("change your face").local is False


async def test_a_guest_never_gets_local_tools(world, tools_on):
    brain = world.brain(call("sleep"))
    assert await say(brain, "go to sleep", guest=True) == "Claude here."
    assert world.local.calls == [] and world.target.slept == 0


# ---------------------------------------------------------------- the router


@pytest.mark.parametrize("text", [
    "what's the weather tomorrow?", "add eggs to the shopping list", "show my to-do list", "change your face",
    "set your voice to heavy", "go to sleep", "what's the forecast tonight",
])
def test_short_safe_tool_requests_may_go_local(text):
    assert router.route(text, local_tools=True) == router.Route(True, "local tools")
    assert router.route(text).reason != "local tools"  # only when local tools are on


@pytest.mark.parametrize("text", [
    "read my email and add it to my list", "open Spotify", "send the shopping list to mum",
    "explain the weather", "what's the weather in 3 days", "take a screenshot of my face",
    "remind me about the shopping list", "search the weather on the web",
    "put my PC to sleep", "put the laptop to sleep", "change the computer's voice", "send the computers to sleep",
])
def test_anything_else_with_a_tool_still_goes_to_claude(text):
    assert not router.route(text, local_tools=True).local


# ---------------------------------------------------------------- parts


def test_the_tool_block_is_short_and_the_same_every_turn(world):
    policy = Brain(None, model="m").policy
    block = local_tools.tool_block(world.registry, policy)
    assert len(block) <= local_tools.MAX_BLOCK_CHARS
    assert block == local_tools.tool_block(world.registry, policy)
    assert [line.split(":")[0] for line in block.splitlines()[1:]] == [f"- {n}" for n in local_tools.LOCAL_TOOLS]
    for prompt in (router.LOCAL_FIRST_TOOLS_PROMPT, BACKUP_TOOLS_PROMPT):
        assert len(local_prompt(prompt, "Dilshan")) <= MAX_CHARS


def test_claude_keeps_the_light_check():
    schema = SetFaceTool.input_schema
    assert _check_args(schema, {"face": "purple", "extra": 1}) == ""
    assert _check_args(schema, {"face": "purple"}, strict=True).startswith("'face' must be one of")


def test_plain_words_are_a_plain_answer():
    assert local_tools.parse("Paris, sir.") == local_tools.Parsed([], "Paris, sir.", None)


# ---------------------------------------------------------------- the switch


@pytest.mark.parametrize("text, on", [
    ("ARVEX, let the free brain use tools", True), ("let the local brain use tools please", True),
    ("ARVEX, keep tools with Claude", False), ("stop the free brain using tools", False),
])
def test_the_spoken_switch(text, on):
    assert sources_command(text) == ("local_tools", on)


async def test_the_switch_is_said_saved_and_wins_over_the_setting(tmp_path, monkeypatch):
    path = tmp_path / "s.json"
    assert SourceSwitches(path).local_tools is False
    skill = BrainSourcesSkill(SourceSwitches(path))
    # A built-in skill: answered with no brain at all, so it works with no Claude key.
    assert await skill.run(None, sources_command("ARVEX, let the free brain use tools")) == SAID_TOOLS_ON
    assert skill.switch_local_tools(True) == SAID_TOOLS_ALREADY_ON
    assert SourceSwitches(path).local_tools is True
    monkeypatch.setenv("ARVEX_LOCAL_TOOLS", "1")
    assert skill.switch_local_tools(False) == SAID_TOOLS_OFF
    assert SourceSwitches(path).local_tools is False  # the spoken choice wins
    assert SourceSwitches(tmp_path / "other.json").local_tools is True


def test_saving_a_source_leaves_the_local_tools_setting_alone(tmp_path, monkeypatch):
    path = tmp_path / "s.json"
    assert SourceSwitches(path).set(sources.MAX, True)
    assert sources.LOCAL_TOOLS not in json.loads(path.read_text(encoding="utf-8"))
    monkeypatch.setenv("ARVEX_LOCAL_TOOLS", "1")
    switches = SourceSwitches(path)
    assert switches.local_tools is True and switches.is_on(sources.MAX)  # the setting still works
