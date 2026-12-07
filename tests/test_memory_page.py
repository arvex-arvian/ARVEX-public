"""Listing, forgetting everything, and the memory page (issue #95). No mic, speakers or API key."""

import asyncio

import pytest
from aiohttp.test_utils import TestClient, TestServer

from arvex import memory as mem
from arvex.assistant import Assistant
from arvex.commands import memory_command
from arvex.hub import UIHub
from arvex.memory import MemoryStore
from arvex.server import create_app
from arvex.store import Store

from .fakes import FakeBrain, FakeSynth, RecordingHub
from .test_assistant import wait_for


@pytest.fixture
def memory(tmp_path):
    store = MemoryStore(Store(tmp_path / "arvex.db"))
    yield store
    store.close()


@pytest.fixture
async def office(memory):
    hub, brain = RecordingHub(), FakeBrain()
    assistant = Assistant(hub, brain, FakeSynth(), follow_up_seconds=0, memory=memory)
    task = asyncio.create_task(assistant.run())
    await wait_for(lambda: hub.states() == ["idle"])

    async def say(text):
        before = len(hub.states())
        assistant.ask(text)
        await wait_for(lambda: len(hub.states()) > before and hub.states()[-1] == "idle")
        return [m["text"] for m in hub.of_type("transcript") if m["role"] == "assistant" and m["final"]][-1]

    yield assistant, hub, brain, say
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def fill(memory, n):
    for i in range(n):
        await memory.add(f"Fact number {i}.")


# --- the command matcher ---

@pytest.mark.parametrize("text,kind", [
    ("What do you remember about me?", "list"), ("What do you know about me", "list"),
    ("Arvex, what do you remember?", "list"), ("List my memories", "list"),
    ("Forget everything", "forget_all"), ("Forget everything about me.", "forget_all"),
    ("Forget all my memories", "forget_all"), ("Please wipe your memory", "forget_all"),
    ("Delete all my memories", "forget_all"),
    ("Show my memories", "show"), ("Open the memory page", "show"), ("show me my notes", "show"),
    ("Close that", "close"), ("Close the memory page", "close"),
])
def test_memory_commands(text, kind):
    assert memory_command(text) == (kind, "")


@pytest.mark.parametrize("text", [
    "Forget my address", "Forget that", "Forget what I said about the dentist", "What do you think about me",
    "Remember that I like jazz", "What do you remember about the meeting we had in Paris last summer",
    "Close the door", "Show me the weather", "Switch to the hologram face", "",
])
def test_other_speech_is_not_a_memory_command(text):
    assert memory_command(text) is None


@pytest.mark.parametrize("text", ["yes, do it", "Yes do it.", "Yes, do it please", "yes do it sir"])
def test_wipe_confirmation_variants(text):
    assert mem.is_wipe_confirm(text)


@pytest.mark.parametrize("text", ["yes", "ok", "sure", "yes please", "do it", "no", "yes do it later", ""])
def test_a_plain_yes_does_not_confirm_a_wipe(text):
    assert not mem.is_wipe_confirm(text)


# --- store helpers ---

async def test_count_recent_and_delete_all(memory):
    await fill(memory, 4)
    assert await memory.count() == 4
    assert [f.text for f in await memory.recent(2)] == ["Fact number 3.", "Fact number 2."]
    memory.arm_forget_all()
    assert await memory.delete_all() == 4
    assert await memory.count() == 0
    assert not memory.take_forget_all()  # deleting also disarms


def test_forget_all_is_armed_for_one_answer_only(memory):
    assert not memory.take_forget_all()
    memory.arm_forget_all()
    assert memory.take_forget_all()
    assert not memory.take_forget_all()


def test_forget_all_lapses_after_a_while(memory, monkeypatch):
    memory.arm_forget_all()
    real = mem.time.monotonic()
    monkeypatch.setattr(mem.time, "monotonic", lambda: real + mem.WIPE_ARMED_SECONDS + 1)
    assert not memory.take_forget_all()


# --- listing, by voice ---

async def test_listing_with_nothing_on_file(office):
    _, _, brain, say = office
    assert await say("What do you remember about me?") == mem.SAID_NOTHING_ON_FILE
    assert brain.prompts == []


async def test_listing_reads_a_short_list_in_full(office, memory):
    _, _, brain, say = office
    await memory.add("His son is called Arvian.")
    await memory.add("He drinks black coffee")
    said = await say("What do you remember about me?")
    assert said == "Here's what I have on file. He drinks black coffee. His son is called Arvian."
    assert brain.prompts == []


async def test_listing_a_long_list_gives_count_and_latest_few(office, memory):
    _, _, _, say = office
    await fill(memory, 8)
    said = await say("What do you know about me?")
    assert said.startswith("I have 8 things on file.")
    assert "Fact number 7." in said and "Fact number 5." in said and "Fact number 4." not in said
    assert "memory page" in said


# --- forget one ---

async def test_forget_one_keeps_going_through_the_forget_tool(office, memory):
    _, _, brain, say = office
    await memory.add("His address is 4 Elm Road.")
    await say("Forget my address")
    assert brain.prompts == ["Forget my address"]  # Claude and the existing tool handle this one
    assert await memory.count() == 1  # the fake brain called nothing, so nothing was touched by code here


# --- forget all ---

async def test_forget_all_asks_first_and_deletes_nothing(office, memory):
    _, _, brain, say = office
    await fill(memory, 3)
    said = await say("Forget everything")
    assert "all 3 things" in said and "yes, do it" in said
    assert await memory.count() == 3
    assert brain.prompts == []


async def test_forget_all_then_yes_do_it_wipes_everything(office, memory):
    _, _, brain, say = office
    await fill(memory, 3)
    await say("Forget everything")
    assert await say("Yes, do it") == mem.SAID_WIPED
    assert await memory.count() == 0
    assert brain.prompts == []


@pytest.mark.parametrize("answer", ["no", "No thanks", "yes", "sure", "maybe"])
async def test_forget_all_cancelled_by_no_or_another_answer(office, memory, answer):
    _, _, brain, say = office
    await fill(memory, 3)
    await say("Forget everything")
    assert await say(answer) == mem.SAID_WIPE_CANCELLED
    assert await memory.count() == 3
    assert brain.prompts == []


async def test_forget_all_is_cancelled_after_one_turn(office, memory):
    _, _, _, say = office
    await fill(memory, 3)
    await say("Forget everything")
    await say("What do you remember about me?")  # any other turn uses up the question
    assert await say("Yes, do it") != mem.SAID_WIPED
    assert await memory.count() == 3


async def test_yes_do_it_alone_wipes_nothing(office, memory):
    _, _, brain, say = office
    await fill(memory, 3)
    await say("Yes, do it")
    assert await memory.count() == 3
    assert brain.prompts == ["Yes, do it"]  # an ordinary sentence for Claude, which has no wipe tool


async def test_a_longer_answer_cancels_and_is_still_answered(office, memory):
    _, _, brain, say = office
    await fill(memory, 2)
    await say("Forget everything")
    said = await say("What is the weather like in London today")
    assert said.startswith(mem.SAID_WIPE_CANCELLED)
    assert brain.prompts == ["What is the weather like in London today"]
    assert await memory.count() == 2


async def test_forget_all_with_nothing_stored(office):
    _, _, _, say = office
    assert await say("Forget everything") == mem.SAID_NOTHING_ON_FILE


async def test_memory_commands_when_memory_is_off():
    hub = RecordingHub()
    assistant = Assistant(hub, FakeBrain(), FakeSynth(), follow_up_seconds=0)
    task = asyncio.create_task(assistant.run())
    try:
        await wait_for(lambda: hub.states() == ["idle"])
        assistant.ask("Forget everything")
        await wait_for(lambda: hub.states()[-1:] == ["idle"] and len(hub.states()) > 1)
        final = [m["text"] for m in hub.of_type("transcript") if m["role"] == "assistant" and m["final"]]
        assert final == [mem.SAID_MEMORY_OFF]
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


# --- the page, by voice ---

async def test_show_and_close_the_memory_page_by_voice(office):
    _, hub, brain, say = office
    assert await say("Show my memories") == mem.SAID_PAGE_OPEN
    assert hub.of_type("panel") == [{"type": "panel", "name": "memory", "open": True}]
    assert await say("Close that") == mem.SAID_PAGE_CLOSED
    assert hub.of_type("panel")[-1] == {"type": "panel", "name": "memory", "open": False}
    assert brain.prompts == []


async def test_close_that_goes_to_claude_when_the_page_is_not_open(office):
    _, hub, brain, say = office
    await say("Close that")
    assert brain.prompts == ["Close that"]
    assert hub.of_type("panel") == []


async def test_closing_the_page_by_hand_is_noticed(office):
    assistant, _, brain, say = office
    await say("Show my memories")
    await assistant._on_ui_message({"type": "panel", "name": "memory", "open": False})
    await say("Close that")
    assert brain.prompts == ["Close that"]


async def test_panel_message_carries_no_personal_data(office, memory):
    _, hub, _, say = office
    await memory.add("His address is 4 Elm Road.")
    await say("Show my memories")
    # Leave out the random clip ids: one can contain "Elm" by chance (it did once in CI).
    shown = [{k: v for k, v in m.items() if k not in ("id", "url")} for m in hub.sent]
    assert "Elm Road" not in str(shown) and "Elm" not in str(shown)


# --- the page's endpoints ---

@pytest.fixture
async def client(memory):
    async with TestClient(TestServer(create_app(UIHub(), memory=memory))) as c:
        yield c


async def test_list_endpoint_returns_facts_newest_first(client, memory):
    first = await memory.add("His son is called Arvian.")
    second = await memory.add("He likes jazz.")
    resp = await client.get("/api/memories")
    assert resp.status == 200
    assert resp.headers["Cache-Control"] == "no-store"
    facts = (await resp.json())["facts"]
    assert [f["id"] for f in facts] == [second, first]
    assert set(facts[0]) == {"id", "text", "created_at"}


async def test_delete_endpoint_removes_the_fact_and_it_is_not_recalled(client, memory):
    keep = await memory.add("He likes jazz.")
    gone = await memory.add("His address is 4 Elm Road.")
    assert await memory.recall("what is my address")
    resp = await client.delete(f"/api/memories/{gone}", headers={"X-ARVEX": "1"})
    assert resp.status == 200 and await resp.json() == {"deleted": True}
    assert await memory.recall("what is my address") == []
    assert [f.id for f in await memory.all()] == [keep]
    resp = await client.delete(f"/api/memories/{gone}", headers={"X-ARVEX": "1"})
    assert await resp.json() == {"deleted": False}


@pytest.mark.parametrize("method,path", [("get", "/api/memories"), ("delete", "/api/memories/1")])
async def test_endpoints_reject_non_loopback_requests(client, memory, method, path):
    await memory.add("He likes jazz.")
    resp = await getattr(client, method)(path, headers={"Host": "evil.example:8765", "X-ARVEX": "1"})
    assert resp.status == 403
    assert await memory.count() == 1


async def test_endpoints_reject_a_foreign_origin(client, memory):
    fact = await memory.add("He likes jazz.")
    bad = {"Origin": "http://evil.example", "X-ARVEX": "1"}
    assert (await client.get("/api/memories", headers=bad)).status == 403
    assert (await client.delete(f"/api/memories/{fact}", headers=bad)).status == 403
    assert await memory.count() == 1


async def test_delete_needs_the_origin_or_the_guard_header(client, memory):
    fact = await memory.add("He likes jazz.")
    assert (await client.delete(f"/api/memories/{fact}")).status == 403
    assert await memory.count() == 1
    origin = f"http://127.0.0.1:{client.server.port}"
    resp = await client.delete(f"/api/memories/{fact}", headers={"Origin": origin})
    assert resp.status == 200 and await memory.count() == 0


async def test_delete_rejects_a_bad_id(client):
    assert (await client.delete("/api/memories/abc", headers={"X-ARVEX": "1"})).status == 400


async def test_there_is_no_wipe_endpoint(client, memory):
    await memory.add("He likes jazz.")
    assert (await client.delete("/api/memories", headers={"X-ARVEX": "1"})).status in (404, 405)
    assert await memory.count() == 1


async def test_no_memory_endpoints_without_a_memory_store():
    async with TestClient(TestServer(create_app(UIHub()))) as c:
        assert (await c.get("/api/memories")).status == 404
