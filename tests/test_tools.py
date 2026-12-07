import asyncio
import datetime as dt

import pytest

from arvex.brain import MAX_TOOL_RESULT_CHARS, REFUSAL_REPLY, TOOL_FILLERS, Brain
from arvex.tools import ImagePart, Tier, Tool, ToolRegistry, ToolResult

from .fakes import FakeClient, FakeStream, tool_round, tool_use

NOW = dt.datetime(2026, 10, 25, 9, 30)


class Echo(Tool):
    name = "echo"
    description = "Echo a word."
    input_schema = {"type": "object", "properties": {"word": {"type": "string"}}, "required": ["word"]}
    tier = Tier.SAFE
    untrusted = False

    def __init__(self):
        self.calls = []

    async def run(self, args, ctx):
        self.calls.append(args)
        return ToolResult("echo " + args["word"])


class Boom(Tool):
    name = "boom"
    description = "Always fails."

    async def run(self, args, ctx):
        raise RuntimeError("kaput")


class Slow(Tool):
    name = "slow"
    description = "Takes a while."

    def __init__(self, seconds, timeout=10.0):
        self.seconds = seconds
        self.timeout = timeout

    async def run(self, args, ctx):
        await asyncio.sleep(self.seconds)
        return ToolResult("done")


class Big(Echo):
    async def run(self, args, ctx):
        return ToolResult("x" * 10000)


def make(replies, *tools, **kwargs):
    registry = ToolRegistry()
    for tool in tools:
        registry.register(tool)
    kwargs.setdefault("web_search", False)  # these tests are about local tools
    client = FakeClient(replies)
    return client, Brain(client, model="claude-opus-5-5", tools=registry, **kwargs)


async def collect(brain, text="Hi"):
    return "".join([part async for part in brain.reply(text, now=NOW)])


def results_in(request):
    return request["messages"][-1]["content"]


def test_registry_lists_schemas_and_rejects_duplicates():
    registry = ToolRegistry()
    registry.register(Echo())
    assert len(registry) == 1
    assert registry.schemas() == [
        dict(name="echo", description="Echo a word.", input_schema=Echo.input_schema)]
    with pytest.raises(ValueError):
        registry.register(Echo())


async def test_no_tools_request_is_unchanged():
    plain = FakeClient([["Hi."]])
    empty = FakeClient([["Hi."]])
    await collect(Brain(plain, model="claude-opus-5-5", web_search=False))
    await collect(Brain(empty, model="claude-opus-5-5", tools=ToolRegistry(), web_search=False))
    assert "tools" not in plain.requests[0]
    assert plain.requests == empty.requests


async def test_single_tool_call_then_streamed_answer():
    client, brain = make([tool_round(tool_use("t1", "echo", word="hi")), ["It ", "said hi."]], Echo())
    brain.tool_set = "all"  # every tool in full; the core set is in test_brain_toolset.py (#1962)
    assert await collect(brain) == "It said hi."
    assert client.requests[0]["tools"][0]["name"] == "echo"
    result = results_in(client.requests[1])[0]
    assert result == dict(type="tool_result", tool_use_id="t1", content="echo hi", is_error=False)
    assert brain.history[-1] == dict(role="assistant", content="It said hi.")
    assert all(isinstance(m["content"], str) for m in brain.history)


async def test_chained_tool_calls():
    client, brain = make([tool_round(tool_use("a", "echo", word="1")),
                          tool_round(tool_use("b", "echo", word="2")), ["Done."]], Echo())
    assert await collect(brain) == "Done."
    assert len(client.requests) == 3
    assert results_in(client.requests[2])[0]["tool_use_id"] == "b"


async def test_failing_tool_becomes_error_result():
    client, brain = make([tool_round(tool_use("t1", "boom")), ["Sorry."]], Boom())
    assert await collect(brain) == "Sorry."
    result = results_in(client.requests[1])[0]
    assert result["is_error"] is True and "RuntimeError" in result["content"] and "kaput" not in result["content"]


@pytest.mark.parametrize("block", [tool_use("t1", "echo"), tool_use("t1", "echo", word=3),
                                   tool_use("t1", "nope")])
async def test_bad_arguments_and_unknown_tool_are_errors(block):
    echo = Echo()
    client, brain = make([tool_round(block), ["Sorry."]], echo)
    assert await collect(brain) == "Sorry."
    assert results_in(client.requests[1])[0]["is_error"] is True
    assert echo.calls == []


async def test_tool_timeout_is_an_error_result():
    client, brain = make([tool_round(tool_use("t1", "slow")), ["Too slow."]], Slow(5, timeout=0.05))
    assert await collect(brain) == "Too slow."
    result = results_in(client.requests[1])[0]
    assert result["is_error"] is True and "timed out" in result["content"]


async def test_long_results_are_capped():
    client, brain = make([tool_round(tool_use("t1", "echo", word="a")), ["Ok."]], Big())
    await collect(brain)
    assert len(results_in(client.requests[1])[0]["content"]) == MAX_TOOL_RESULT_CHARS


async def test_call_cap_ends_with_a_request_without_tools():
    replies = [tool_round(tool_use("t" + str(n), "echo", word="x")) for n in range(2)] + [["Enough."]]
    client, brain = make(replies, Echo(), max_tool_calls=2)
    assert await collect(brain) == "Enough."
    assert "tools" in client.requests[1] and "tools" not in client.requests[2]


async def test_more_blocks_than_budget_all_get_results():
    echo = Echo()
    blocks = [tool_use("t" + str(n), "echo", word="x") for n in range(3)]
    client, brain = make([tool_round(*blocks), ["Done."]], echo, max_tool_calls=2)
    assert await collect(brain) == "Done."
    results = results_in(client.requests[1])
    assert [r["tool_use_id"] for r in results] == ["t0", "t1", "t2"]
    assert [r["is_error"] for r in results] == [False, False, True]
    assert len(echo.calls) == 2


async def test_filler_spoken_once_for_slow_tool_and_not_stored():
    replies = [tool_round(tool_use("a", "slow")), tool_round(tool_use("b", "slow")), ["Finished."]]
    client, brain = make(replies, Slow(0.1), tool_filler_delay=0.02)
    assert await collect(brain) in {f + " Finished." for f in TOOL_FILLERS}
    assert brain.history[-1]["content"] == "Finished."


async def test_no_filler_for_fast_tool_or_when_already_speaking():
    client, brain = make([tool_round(tool_use("a", "echo", word="x")), ["Hi."]], Echo(), tool_filler_delay=0.5)
    assert await collect(brain) == "Hi."
    client, brain = make([tool_round(tool_use("a", "slow"), text=["Checking. "]), ["Done."]],
                         Slow(0.1), tool_filler_delay=0.02)
    assert await collect(brain) == "Checking. Done."


async def test_cancel_during_tool_stores_nothing():
    client, brain = make([tool_round(tool_use("a", "slow")), ["Never."]], Slow(5))
    task = asyncio.ensure_future(collect(brain))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert brain.history == []


async def test_refusal_after_tool_stores_nothing():
    client, brain = make([tool_round(tool_use("a", "echo", word="x")),
                          FakeStream([], stop_reason="refusal")], Echo())
    assert await collect(brain) == REFUSAL_REPLY
    assert brain.history == []


class Picture(Echo):
    name = "picture"

    async def run(self, args, ctx):
        return ToolResult("A picture of the desk.", images=[ImagePart("image/jpeg", b"\xff\xd8jpeg")])


async def test_call_tool_keeps_the_text_when_the_result_has_an_image():
    _, brain = make([], Picture())
    text, ok = await brain.call_tool("picture", {"word": "x"}, "show me the desk")
    assert ok and text == "A picture of the desk."  # the image itself never comes back


async def test_text_then_tool_then_text_keeps_the_words_in_order():
    client, brain = make([tool_round(tool_use("a", "echo", word="x"), text=["Let me ch", "eck"]),
                          ["Done, s", "ir."]], Echo())
    assert await collect(brain) == "Let me checkDone, sir."
    assert brain.history[-1]["content"] == "Let me checkDone, sir."
