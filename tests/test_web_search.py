import asyncio
import datetime as dt
from types import SimpleNamespace

import pytest

from arvex.assistant import Assistant
from arvex.brain import Brain
from arvex.commands import web_search_command

from .fakes import FakeBrain, FakeClient, FakeStream, FakeSynth, RecordingHub, tool_use

NOW = dt.datetime(2026, 10, 25, 9, 30)


def search_block():
    return SimpleNamespace(type="server_tool_use", id="srv1", name="web_search", input={"query": "mars"})


def result_block(*pages):
    items = [SimpleNamespace(type="web_search_result", url=url, title=title, page_age=None)
             for title, url in pages]
    return SimpleNamespace(type="web_search_tool_result", tool_use_id="srv1", content=items)


def error_block():
    err = SimpleNamespace(type="web_search_tool_result_error", error_code="unavailable")
    return SimpleNamespace(type="web_search_tool_result", tool_use_id="srv1", content=err)


async def collect(brain, text="What's the latest on Mars?"):
    return "".join([part async for part in brain.reply(text, now=NOW)])


def search_tools(request):
    return [t for t in request.get("tools", []) if t.get("type", "").startswith("web_search")]


async def test_search_tool_is_sent_with_a_use_limit():
    client = FakeClient([["Hi."]])
    await collect(Brain(client, model="claude-sonnet-5-5", web_search=True, web_search_max_uses=2))
    tools = search_tools(client.requests[0])
    assert len(tools) == 1 and tools[0]["max_uses"] == 2
    assert "search the web" in client.requests[0]["system"][0]["text"]


async def test_search_tool_is_not_sent_when_off():
    client = FakeClient([["Hi."]])
    await collect(Brain(client, model="claude-sonnet-5-5", web_search=False))
    assert "tools" not in client.requests[0]
    assert "switched off" in client.requests[0]["system"][0]["text"]


async def test_sources_extracted_and_spoken_text_is_clean():
    content = [search_block(),
               result_block(("Mars news", "https://www.bbc.co.uk/news/1"),
                            ("Same site again", "https://www.bbc.co.uk/news/1"),
                            ("NASA update", "https://nasa.gov/mars"))]
    client = FakeClient([FakeStream(["NASA has paused the mission, sir."], content=content)])
    brain = Brain(client, model="claude-sonnet-5-5")

    text = await collect(brain)

    assert text == "NASA has paused the mission, sir."
    assert "http" not in text and "bbc" not in text
    assert brain.public_sources() == [{"title": "Mars news", "site": "bbc.co.uk"},
                                      {"title": "NASA update", "site": "nasa.gov"}]
    assert brain.history[-1]["content"] == text  # stored history stays plain text


async def test_sources_capped_at_five():
    pages = [(f"Page {n}", f"https://site{n}.com/a") for n in range(8)]
    client = FakeClient([FakeStream(["Done."], content=[result_block(*pages)])])
    brain = Brain(client, model="claude-sonnet-5-5")
    await collect(brain)
    assert len(brain.public_sources()) == 5


async def test_server_blocks_never_reach_the_local_registry():
    from arvex.tools import ToolRegistry

    content = [search_block(), result_block(("T", "https://a.com/x"))]
    client = FakeClient([FakeStream(["Fine."], stop_reason="end_turn", content=content)])
    brain = Brain(client, model="claude-sonnet-5-5", tools=ToolRegistry())
    assert await collect(brain) == "Fine."
    assert len(client.requests) == 1


async def test_pause_turn_is_continued():
    first = FakeStream(["Let me check. "], stop_reason="pause_turn", content=[search_block()])
    second = FakeStream(["It is paused, sir."], content=[result_block(("T", "https://a.com/x"))])
    client = FakeClient([first, second])
    brain = Brain(client, model="claude-sonnet-5-5")

    assert await collect(brain) == "Let me check. It is paused, sir."

    assert len(client.requests) == 2
    resumed = client.requests[1]["messages"]
    assert resumed[-1]["role"] == "assistant" and resumed[-1]["content"] == [first.content[0]]
    assert brain.public_sources() == [{"title": "T", "site": "a.com"}]


async def test_pause_turn_cannot_loop_forever():
    client = FakeClient([FakeStream(["x"], stop_reason="pause_turn", content=[search_block()]) for _ in range(10)])
    brain = Brain(client, model="claude-sonnet-5-5")
    await collect(brain)
    assert len(client.requests) <= 5


async def test_search_error_gives_no_sources_and_no_crash():
    client = FakeClient([FakeStream(["I couldn't reach the web, sir."], content=[search_block(), error_block()])])
    brain = Brain(client, model="claude-sonnet-5-5")
    assert await collect(brain) == "I couldn't reach the web, sir."
    assert brain.public_sources() == []


async def test_local_tool_use_still_works_alongside_search():
    from arvex.tools import ToolRegistry

    client = FakeClient([FakeStream([], stop_reason="tool_use", content=[tool_use("t1", "nope")]), ["Ok."]])
    brain = Brain(client, model="claude-sonnet-5-5", tools=ToolRegistry())
    assert await collect(brain) == "Ok."


@pytest.mark.parametrize("text, expected", [
    ("Turn off web search", False),
    ("ARVEX, turn off web search please", False),
    ("Stop searching the web", False),
    ("Turn on web search", True),
    ("Start searching the web again", True),
    ("Web search on", True),
    ("Turn web search back on", True),
    ("No more web search", False),
])
def test_web_search_commands(text, expected):
    assert web_search_command(text) is expected


@pytest.mark.parametrize("text", [
    "What is web search?",
    "How does web search work",
    "Search the web for the best pizza in town and tell me about it",
    "Turn off the lights",
    "Search the web for news on Mars",
    "search the web for bus stop times",
    "Search the web for when the shop opens",
    "Change your face",
    "",
])
def test_other_requests_are_not_web_search_commands(text):
    assert web_search_command(text) is None


class SourcesBrain(FakeBrain):
    web_search = True

    def public_sources(self):
        return [{"title": "Mars news", "site": "bbc.co.uk"}]


async def run_one(brain, text):
    hub = RecordingHub()
    assistant = Assistant(hub, brain, FakeSynth(), follow_up_seconds=0)
    task = asyncio.create_task(assistant.run())
    try:
        assistant.ask(text)
        for _ in range(300):
            await asyncio.sleep(0.01)
            if len(hub.states()) > 1 and hub.states()[-1] == "idle":
                break
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    return hub


async def test_sources_event_sent_after_answer():
    hub = await run_one(SourcesBrain("NASA paused it, sir."), "latest on Mars")
    assert hub.of_type("sources") == [{"type": "sources", "items": [{"title": "Mars news", "site": "bbc.co.uk"}]}]
    assert len(hub.of_type("speak")) == 1


async def test_voice_command_toggles_search_and_confirms():
    brain = SourcesBrain()
    hub = await run_one(brain, "turn off web search")
    assert brain.web_search is False
    assert hub.of_type("websearch") == [{"type": "websearch", "enabled": False}]
    assert brain.prompts == []  # handled without asking Claude
    assert hub.of_type("speak")[0]["text"] == "Web search is off. I'll answer from what I know."
    assert hub.of_type("sources") == []
