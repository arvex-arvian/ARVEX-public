"""Chat turns are one Claude call with no tool choice (#1962); anything that may need a tool keeps its tools."""

import logging

import pytest

from arvex.brain import Brain
from arvex.brain.chat_turn import FOLLOW_UP_SECONDS, is_chat
from arvex.tools import ToolRegistry

from .fakes import FakeClient, tool_round, tool_use
from .test_tools import NOW, Echo


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def make(replies, tool_set=None):
    registry = ToolRegistry()
    registry.register(Echo())
    client = FakeClient(replies)
    brain = Brain(client, model="claude-opus-5-5", tools=registry, web_search=False)
    brain.monotonic = Clock()
    if tool_set:
        brain.tool_set = tool_set
    return client, brain


async def say(brain, text, **kw):
    return "".join([p async for p in brain.reply(text, now=NOW, **kw)])


@pytest.mark.parametrize("text", ["Hello!", "Good morning, ARVEX", "Thanks", "Thank you so much", "How are you?",
                                  "Hey there, how are you doing?", "Cheers, mate"])
def test_greetings_and_thanks_are_chat(text):
    assert is_chat(text)


@pytest.mark.parametrize("text", [
    "make it louder", "a bit more", "yes", "do it", "could you make it louder", "go ahead", "the other one",
    "What's the weather?", "Open Spotify", "What's on my calendar?", "Why is the sky blue?", "What is 2 plus 2?",
    "Thank you, now send it", "", "   ", "ශුභ උදෑසනක්"])
def test_orders_follow_ups_and_tool_questions_are_not(text):
    assert not is_chat(text)


@pytest.mark.parametrize("text", [
    "Is it going to rain?", "Who won the match last night?", "What's the score in the Arsenal game?",
    "What song is playing?", "What song is this?", "Hey, is it going to rain?", "Hello, who won the match?",
    "What's the capital of France?", "How about in London?", "Good night"])
def test_questions_that_may_need_a_tool_or_the_web_keep_their_tools(text):
    assert not is_chat(text)  # with no tool choice there is no weather, media or web search (#1969 review)


async def test_a_chat_turn_is_one_call_with_the_same_tools_and_no_tool_choice(caplog):
    client, brain = make([["Hello, Dilshan."], ["Done."]])
    with caplog.at_level(logging.INFO, logger="arvex.brain"):
        assert await say(brain, "Hello!") == "Hello, Dilshan."
    (chat,) = client.requests
    assert chat["tool_choice"] == {"type": "none"}
    assert "Turn kind: chat, one call" in caplog.text and "Hello!" not in caplog.text  # never the words
    brain.monotonic.now += FOLLOW_UP_SECONDS + 1
    await say(brain, "Turn it up")
    assert "tool_choice" not in client.requests[1]
    assert chat["tools"] == client.requests[1]["tools"]  # the cached tools are the same either way


async def test_an_order_keeps_its_tools():
    client, brain = make([tool_round(tool_use("t1", "echo", word="up")), ["Louder."]])
    assert await say(brain, "make it louder") == "Louder."
    assert len(client.requests) == 2 and "tool_choice" not in client.requests[0]


async def test_a_follow_up_to_a_tool_turn_keeps_its_tools_until_the_window_ends():
    client, brain = make([["Done."], ["It's sunny there too."], ["Hi."]])
    await say(brain, "Turn it up")
    brain.monotonic.now += FOLLOW_UP_SECONDS - 1
    assert is_chat("Thanks")  # chat on its own, but here it follows a tool turn
    await say(brain, "Thanks")
    assert "tool_choice" not in client.requests[1]
    brain.monotonic.now += FOLLOW_UP_SECONDS + 1
    await say(brain, "Hello")
    assert client.requests[2]["tool_choice"] == {"type": "none"}


async def test_an_answer_to_an_offer_keeps_its_tools():
    client, brain = make([["Hello. Shall I read your messages?"], ["Here they are."]])
    await say(brain, "Hello")
    assert client.requests[0]["tool_choice"] == {"type": "none"}
    assert is_chat("Thank you")  # chat on its own, but here it answers an offer ("thank you" may mean yes)
    await say(brain, "Thank you")
    assert "tool_choice" not in client.requests[1]


@pytest.mark.parametrize("kw", [{"safe_only": True}, {"guest": True}])
async def test_unsure_and_guest_turns_are_never_chat(kw):
    client, brain = make([["Hi."]])
    await say(brain, "Hello", **kw)
    assert "tool_choice" not in client.requests[0]


async def test_the_all_setting_turns_chat_turns_off():
    client, brain = make([["Hi."]], tool_set="all")
    await say(brain, "Hello")
    assert "tool_choice" not in client.requests[0]


async def test_with_no_tools_there_is_nothing_to_turn_off():
    client = FakeClient([["Hi."]])
    brain = Brain(client, model="claude-opus-5-5", tools=ToolRegistry(), web_search=False)
    await say(brain, "Hello")
    assert "tool_choice" not in client.requests[0] and "tools" not in client.requests[0]
