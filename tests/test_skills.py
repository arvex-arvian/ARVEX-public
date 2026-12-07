import random
import sys

import pytest

from arvex.assistant import Assistant
from arvex.skills import SKILL_FAILED, Skill, SkillContext, discover, find_skill, load_skills, run_skill
from arvex.skills.coin import CoinSkill
from arvex.tools import Tool, ToolResult

from .fakes import FakeBrain, FakeSynth, RecordingHub
from .test_assistant import running, wait_for  # noqa: F401  (running is a fixture)


class Echo(Tool):
    name = "echo"
    description = "Echo."

    async def run(self, args, ctx):
        return ToolResult("ok")


@pytest.fixture
def skill_package(tmp_path, monkeypatch):
    """A throwaway package of skill modules, so discovery is tested on files, as ARVEX finds them."""
    pkg = tmp_path / "fake_skills"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    (pkg / "b_echo.py").write_text(
        "from arvex.skills import Skill\n"
        "from tests.test_skills import Echo\n"
        "class EchoSkill(Skill):\n"
        "    order = 10\n"
        "    def tools(self):\n"
        "        return [Echo()]\n"
        "    def match(self, text):\n"
        "        return text if text.startswith('echo ') else None\n"
        "    async def run(self, ctx, request):\n"
        "        return request[5:]\n")
    (pkg / "a_off.py").write_text(
        "from arvex.skills import Skill\n"
        "class OffSkill(Skill):\n"
        "    def setup(self, ctx):\n"
        "        return False\n")
    (pkg / "c_broken.py").write_text("raise RuntimeError('broken on import')\n")
    (pkg / "_private.py").write_text("raise RuntimeError('never imported')\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    yield "fake_skills"
    for name in [m for m in sys.modules if m == "fake_skills" or m.startswith("fake_skills.")]:
        del sys.modules[name]


def test_discover_finds_skills_in_files_and_skips_broken_ones(skill_package):
    found = discover(skill_package)
    assert [c.__name__ for c in found] == ["OffSkill", "EchoSkill"]
    assert [c.name for c in found] == ["a_off", "b_echo"]  # named after their file


def test_load_skills_leaves_out_skills_that_are_off(skill_package):
    skills = load_skills(SkillContext(), skill_package)
    assert [s.name for s in skills] == ["b_echo"]
    assert [t.name for t in skills[0].tools()] == ["echo"]


def test_arvex_skills_load():
    names = [s.name for s in load_skills(SkillContext())]
    assert "coin" in names


def test_first_matching_skill_wins_and_a_raising_match_is_skipped():
    class Raises(Skill):
        name = "raises"

        def match(self, text):
            raise ValueError

    class Takes(Skill):
        name = "takes"

        def match(self, text):
            return "yes"

    skill, request = find_skill([Raises(), Takes()], "anything")
    assert skill.name == "takes" and request == "yes"
    assert find_skill([], "anything") is None


async def test_a_failing_skill_says_so_once():
    class Fails(Skill):
        name = "fails"

        async def run(self, ctx, request):
            raise RuntimeError("boom")

    assert [p async for p in run_skill(Fails(), SkillContext(), "x")] == [SKILL_FAILED]


async def test_a_skill_can_stream_its_answer():
    class Streams(Skill):
        async def run(self, ctx, request):
            async def pieces():
                yield "One. "
                yield "Two."
            return pieces()

    assert [p async for p in run_skill(Streams(), SkillContext(), "x")] == ["One. ", "Two."]


@pytest.mark.parametrize("text, wanted", [
    ("Flip a coin", "coin"), ("ARVEX, toss a coin please", "coin"), ("flip coin", "coin"),
    ("Roll a die", "die"), ("Hey Arvex, roll the dice for me", "die"),
])
def test_coin_commands(text, wanted):
    assert CoinSkill().match(text) == wanted


@pytest.mark.parametrize("text", ["what is a coin flip", "flip a coin and tell me the weather", "roll",
                                  "Should I flip a coin?", "I rolled a die yesterday", ""])
def test_other_speech_is_not_a_coin_command(text):
    assert CoinSkill().match(text) is None


async def test_coin_answers():
    skill = CoinSkill(random.Random(1))
    assert await skill.run(SkillContext(), "coin") in ("Heads.", "Tails.")
    assert (await skill.run(SkillContext(), "die")).startswith("You rolled a ")


async def test_assistant_answers_a_skill_without_claude(running):  # noqa: F811
    hub, brain, synth = RecordingHub(), FakeBrain(), FakeSynth()
    skill = CoinSkill(random.Random(2))
    assistant = running(Assistant(hub, brain, synth, follow_up_seconds=0, skills=[skill]))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("Flip a coin")
    await wait_for(lambda: synth.texts and synth.texts[0] in ("Heads.", "Tails."))
    assert brain.prompts == []
    assert assistant.skill_context.assistant is assistant


async def test_built_in_commands_still_come_before_skills(running):  # noqa: F811
    class Greedy(Skill):
        name = "greedy"

        def match(self, text):
            return text

        async def run(self, ctx, request):
            return "greedy"

    hub, brain, synth = RecordingHub(), FakeBrain(), FakeSynth()
    assistant = running(Assistant(hub, brain, synth, follow_up_seconds=0, skills=[Greedy()]))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("go to sleep")
    await wait_for(lambda: hub.states()[-1:] == ["sleeping"])
    assert "greedy" not in synth.texts


async def test_a_hanging_skill_is_cut_off(monkeypatch):
    import asyncio

    from arvex import skills as skills_module

    monkeypatch.setattr(skills_module, "SKILL_TIMEOUT", 0.05)

    class Hangs(Skill):
        async def run(self, ctx, request):
            await asyncio.sleep(10)

    class StreamHangs(Skill):
        async def run(self, ctx, request):
            async def pieces():
                yield "First. "
                await asyncio.sleep(10)
                yield "never"
            return pieces()

    assert [p async for p in run_skill(Hangs(), SkillContext(), "x")] == [SKILL_FAILED]
    assert [p async for p in run_skill(StreamHangs(), SkillContext(), "x")] == ["First. ", SKILL_FAILED]


def test_a_skill_tool_with_a_taken_name_does_not_stop_arvex(monkeypatch, tmp_path):
    from arvex import main as main_module
    from arvex.config import Settings
    from arvex.startup import wiring

    class Clash(Skill):
        name = "clash"

        def tools(self):
            return [Echo(), Echo()]

    monkeypatch.setattr(wiring, "load_skills", lambda ctx: [Clash()])
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    settings = Settings.from_env(tmp_path / "none.env")
    assistant = main_module.build_assistant(settings, RecordingHub(), use_mic=False, use_wake=False)
    assert "echo" in assistant.brain.tools.names()


def test_no_skill_hides_a_hook_under_its_own_name(tmp_path, caplog):
    """#853: a skill's own `session` method or attribute broke find_session for every request."""
    import inspect
    from types import SimpleNamespace

    from arvex.skills import find_session

    skills = load_skills(SkillContext(settings=SimpleNamespace(db_path=tmp_path / "a.db", city="")))
    for skill in skills:
        for hook in ("match", "session", "tools", "setup", "run", "tier_for", "close"):
            own = getattr(skill, hook)
            assert callable(own), f"{skill.name}.{hook} is not a method"
            want = len(inspect.signature(getattr(Skill, hook)).parameters) - 1
            assert len(inspect.signature(own).parameters) == want, f"{skill.name}.{hook} has the wrong arguments"
    with caplog.at_level("ERROR", logger="arvex.skills"):
        find_session(skills, SkillContext(), "what's the weather like")
    assert "failed to read a request" not in caplog.text
