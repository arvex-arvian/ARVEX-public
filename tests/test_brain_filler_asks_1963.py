"""No "One moment." for a call that asks first (#1963). On the Claude path the ticket tool's run holds the spoken
read-back and the answer window, so a filler started 0.5 s in talked over the question. The filler delay is 0 and
the question (or the slow tool) is held open until the test lets it go, so there is no fixed wait anywhere."""

from __future__ import annotations

import asyncio

import pytest

from arvex.brain import TOOL_FILLERS, Brain
from arvex.skills.office_tickets import OfficeTicketsSkill
from arvex.tools import Tier, ToolRegistry

from .fakes import FakeClient, tool_round, tool_use
from .test_assistant import wait_for
from .test_skill_office_tickets import FakeGitea
from .test_tools import Echo


class Held:
    """A spoken question (or a slow tool) that stays open until `release` is set."""

    def __init__(self):
        self.asked = []
        self.release = asyncio.Event()

    async def __call__(self, tool, args, tier):
        self.asked.append((tool.name, tier))
        await self.release.wait()
        return True


class SlowEcho(Echo):
    def __init__(self, held: Held):
        super().__init__()
        self.held = held

    async def run(self, args, ctx):
        self.held.asked.append(("running", None))
        await self.held.release.wait()
        return await super().run(args, ctx)


def brain_with(tool, client, held: Held) -> Brain:
    registry = ToolRegistry()
    registry.register(tool)
    return Brain(client, model="claude-opus-5-5", tools=registry, web_search=False, tool_filler_delay=0.0,
                 confirm=held)


async def said(brain: Brain, held: Held, text: str = "do it") -> list[str]:
    """The brain's whole reply, letting the question go only once it is open (or the slow tool has started)."""
    pieces: list[str] = []

    async def collect():
        async for piece in brain.reply(text):
            pieces.append(piece.strip())

    task = asyncio.create_task(collect())
    await wait_for(lambda: held.asked)
    held.release.set()
    await asyncio.wait_for(task, 5)
    return pieces


async def test_the_ticket_tool_from_claude_gets_no_filler_before_or_during_its_question():
    gitea, held = FakeGitea(), Held()
    [tool] = OfficeTicketsSkill(gitea).tools()
    client = FakeClient([tool_round(tool_use("t1", "create_office_ticket", title="the desk lags")),
                         ["Ticket 1300 created."]])
    pieces = await said(brain_with(tool, client, held), held, "get the office to look at the desk lag")
    assert held.asked == [("create_office_ticket", Tier.CONFIRM)]
    assert gitea.posts()  # the yes still filed it
    assert not set(pieces) & set(TOOL_FILLERS)


@pytest.mark.parametrize("tier", [Tier.CONFIRM, Tier.STRONG])
async def test_no_filler_for_any_tool_that_asks(tier):
    tool, held = Echo(), Held()
    tool.tier = tier
    client = FakeClient([tool_round(tool_use("t1", "echo", word="x")), ["Done."]])
    assert not set(await said(brain_with(tool, client, held), held)) & set(TOOL_FILLERS)
    assert held.asked == [("echo", tier)] and tool.calls


async def test_a_plain_slow_tool_still_gets_its_filler():
    held = Held()
    tool = SlowEcho(held)
    client = FakeClient([tool_round(tool_use("t1", "echo", word="x")), ["Done."]])
    pieces = await said(brain_with(tool, client, held), held)
    assert set(pieces) & set(TOOL_FILLERS) and held.asked == [("running", None)]


def test_a_safe_tool_asks_first_after_web_text():
    brain = brain_with(Echo(), FakeClient([]), Held())
    assert brain._asks_first(tool_use("t1", "echo", word="x"), tainted=True)  # bumped to Confirm: it asks
    assert not brain._asks_first(tool_use("t1", "echo", word="x"), tainted=False)


async def test_a_tier_that_cannot_be_read_keeps_the_turn_and_the_filler():
    class Odd(SlowEcho):
        def tier_for(self, args):
            raise KeyError("to")

    held = Held()
    client = FakeClient([tool_round(tool_use("t1", "echo", word="x")), ["Sorry."]])
    brain = brain_with(Odd(held), client, held)
    assert not brain._asks_first(tool_use("t1", "echo", word="x"))
    held.release.set()  # the gate then meets the same error and reports it as a failed call
    pieces = [piece.strip() async for piece in brain.reply("do it")]
    assert pieces[-1] == "Sorry."


@pytest.mark.parametrize("name, args", [("nope", {"word": "x"}), ("echo", {"word": 5}), ("echo", "not a dict")])
def test_a_call_that_is_refused_at_once_is_not_called_a_question(name, args):
    tool = Echo()
    tool.tier = Tier.CONFIRM
    brain = brain_with(tool, FakeClient([]), Held())
    block = tool_use("t1", name)
    block.input = args
    assert not brain._asks_first(block)  # and a bad argument never reaches the tool's own tier_for
