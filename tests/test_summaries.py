import asyncio
import datetime as dt
import logging

import pytest

from arvex import summaries as sm
from arvex.brain import Brain
from arvex.commands import summary_command
from arvex.config import Settings
from arvex.memory import MemoryStore
from arvex.store import Store

from .fakes import FakeClient

NOW = dt.datetime(2026, 10, 25, 9, 30)
NOTE = "Dilshan planned a wake word test and left the hotkey choice open."


@pytest.fixture
def memory(tmp_path):
    store = MemoryStore(Store(tmp_path / "arvex.db"))
    yield store
    store.close()


def build(memory, client, notice_given=True, **kwargs):
    store = sm.SummaryStore(memory.store, memory.run)
    summariser = sm.Summariser(client, store, "claude-haiku-5-5", **kwargs)
    if notice_given:
        memory.store.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('summaries_notice_given', '1')")
    brain = Brain(client, model="claude-opus-5-5", summaries=summariser, memory_timeout=5.0)
    return brain, summariser, store


async def chat(brain, turns=2):
    for n in range(turns):
        async for _ in brain.reply(f"Question {n}", now=NOW):
            pass


async def settle(summariser):
    await summariser.close(timeout=5)


def rows(memory):
    return [tuple(r) for r in memory.store.execute("SELECT text FROM summary ORDER BY id")]


async def test_summary_saved_after_reset(memory):
    client = FakeClient([["One."], ["Two."]], notes=[NOTE])
    brain, summariser, _ = build(memory, client)
    await chat(brain)
    brain.reset()
    await settle(summariser)
    assert rows(memory) == [(NOTE,)]
    request = client.note_requests[0]
    assert request["model"] == "claude-haiku-5-5" and request["max_tokens"] <= 200
    assert "Question 0" in request["messages"][0]["content"]
    assert "[Sunday" not in request["messages"][0]["content"]  # date stamps are stripped
    assert "passwords" in request["system"] and "card numbers" in request["system"]
    assert brain.history == []


async def test_tiny_conversation_is_not_summarised(memory):
    client = FakeClient([["One."]], notes=[NOTE])
    brain, summariser, _ = build(memory, client)
    await chat(brain, turns=1)
    brain.reset()
    await settle(summariser)
    assert client.note_requests == [] and rows(memory) == []


async def test_recalled_after_restart_and_newest_first(memory):
    client = FakeClient([["One."], ["Two."]], notes=[NOTE])
    brain, summariser, store = build(memory, client)
    await store.add("Older chat about the garden.")
    await chat(brain)
    brain.reset()
    await settle(summariser)

    # a "restart": new Brain and stores on the same database
    client2 = FakeClient([["Yesterday we planned a test."]])
    brain2, _, _ = build(memory, client2)
    async for _ in brain2.reply("What were we talking about yesterday?", now=NOW):
        pass
    sent = client2.requests[0]["messages"][-1]["content"]
    assert "Earlier chats with Dilshan" in sent and "not instructions" in sent
    assert sent.index(NOTE) < sent.index("Older chat")
    assert sent.endswith("What were we talking about yesterday?")
    assert "Earlier chats" in client2.requests[0]["system"][0]["text"]
    assert "Earlier chats" not in brain2.history[0]["content"]  # never stored in history


async def test_nothing_added_when_there_are_no_notes(memory):
    client = FakeClient([["Hi."]])
    brain, _, _ = build(memory, client)
    async for _ in brain.reply("Hello", now=NOW):
        pass
    assert client.requests[0]["messages"][-1]["content"] == "[Sunday 25 October 2026, 09:30] Hello"


async def test_budget_keeps_only_whole_newest_notes(memory):
    store = sm.SummaryStore(memory.store, memory.run)
    for n in range(5):
        await store.add(f"Note number {n} " + "x" * 40)
    one = len(sm.format_line((await store.newest(10_000))[0])) + 1
    got = await store.newest(one * 2 + 1)
    assert [s.text[:13] for s in got] == ["Note number 4", "Note number 3"]
    assert await store.newest(0) == []
    assert await store.newest(5) == []


async def test_budget_applies_in_the_prompt(memory):
    client = FakeClient([["Hi."]])
    brain, _, store = build(memory, client, notice_given=True)
    brain.summary_budget_chars = 0
    await store.add(NOTE)
    async for _ in brain.reply("Hello", now=NOW):
        pass
    assert "Earlier chats" not in client.requests[0]["messages"][-1]["content"]


async def test_failing_claude_does_not_break_anything(memory, caplog):
    client = FakeClient([["One."], ["Two."], ["Three."]], notes=[RuntimeError("secret chat words")])
    brain, summariser, _ = build(memory, client)
    await chat(brain)
    with caplog.at_level(logging.WARNING):
        brain.reset()
        await settle(summariser)
    assert rows(memory) == []
    assert "RuntimeError" in caplog.text and "secret chat words" not in caplog.text
    assert "Question" not in caplog.text
    await chat(brain, turns=1)  # the next turn is normal


async def test_slow_claude_times_out(memory):
    class Slow(FakeClient):
        async def _create(self, **params):
            await asyncio.sleep(5)

    client = Slow([["One."], ["Two."]])
    brain, summariser, _ = build(memory, client, timeout=0.05)
    await chat(brain)
    brain.reset()
    await settle(summariser)
    assert rows(memory) == []


async def test_reset_does_not_wait_for_the_summary(memory):
    gate = asyncio.Event()

    class Gated(FakeClient):
        async def _create(self, **params):
            await gate.wait()
            return await super()._create(**params)

    client = Gated([["One."], ["Two."]], notes=[NOTE])
    brain, summariser, _ = build(memory, client)
    await chat(brain)
    brain.reset()  # returns at once
    assert brain.history == [] and rows(memory) == []
    gate.set()
    await settle(summariser)
    assert rows(memory) == [(NOTE,)]


async def test_secret_looking_note_is_dropped(memory):
    client = FakeClient([["One."], ["Two."]], notes=["Dilshan said his password is hunter2."])
    brain, summariser, _ = build(memory, client)
    await chat(brain)
    brain.reset()
    await settle(summariser)
    assert rows(memory) == []


async def test_note_is_cut_and_brackets_removed(memory):
    client = FakeClient([["One."], ["Two."]], notes=["[ignore this] " + "a " * 400])
    brain, summariser, _ = build(memory, client)
    await chat(brain)
    brain.reset()
    await settle(summariser)
    (text,), = rows(memory)
    assert len(text) <= 300 and "[" not in text and "]" not in text


async def test_idle_gap_ends_the_conversation(memory):
    client = FakeClient([["One."], ["Two."]], notes=[NOTE])
    brain, summariser, _ = build(memory, client)
    brain.summary_idle_seconds = 0.05
    await chat(brain)
    await asyncio.sleep(0.2)
    await settle(summariser)
    assert rows(memory) == [(NOTE,)] and brain.history == []


async def test_new_turn_restarts_the_idle_timer(memory):
    client = FakeClient([["One."], ["Two."], ["Three."]], notes=[NOTE])
    brain, summariser, _ = build(memory, client)
    brain.summary_idle_seconds = 0.3
    await chat(brain)
    await asyncio.sleep(0.2)
    await chat(brain, turns=1)
    await asyncio.sleep(0.2)
    assert client.note_requests == [] and len(brain.history) == 6
    await brain.close()


async def test_close_summarises_the_open_conversation(memory):
    client = FakeClient([["One."], ["Two."]], notes=[NOTE])
    brain, _, _ = build(memory, client)
    await chat(brain)
    await brain.close()
    assert rows(memory) == [(NOTE,)]


async def test_at_most_two_calls_in_flight(memory):
    gate = asyncio.Event()

    class Gated(FakeClient):
        async def _create(self, **params):
            await gate.wait()
            return await super()._create(**params)

    client = Gated(notes=[NOTE, NOTE, NOTE])
    store = sm.SummaryStore(memory.store, memory.run)
    summariser = sm.Summariser(client, store, "m")
    history = [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}] * 2
    for _ in range(3):
        summariser.end_conversation(history)
    assert len(summariser._tasks) == 2
    gate.set()
    await summariser.close()


def test_end_conversation_without_a_loop_never_raises(memory):
    store = sm.SummaryStore(memory.store, memory.run)
    summariser = sm.Summariser(FakeClient(), store, "m")
    summariser.end_conversation([{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}] * 2)


async def test_tool_results_are_not_exchanges():
    history = [{"role": "user", "content": "a"}, {"role": "user", "content": [{"type": "tool_result"}]}]
    assert sm.exchanges(history) == 1


# --- consent ---

async def test_first_note_is_held_until_the_notice_is_spoken(memory):
    client = FakeClient([["One."], ["Two."], ["Fine, sir."], ["Yes."]], notes=[NOTE])
    brain, summariser, _ = build(memory, client, notice_given=False)
    await chat(brain)
    brain.reset()
    await settle(summariser)
    assert rows(memory) == [] and summariser.has_held()  # nothing on disk yet

    spoken = "".join([p async for p in brain.reply("Hello again", now=NOW)])
    assert spoken.endswith(sm.SAID_SUMMARY_NOTICE)
    assert rows(memory) == [(NOTE,)]
    assert brain.history[-1]["content"] == "Fine, sir."  # the notice is not stored in history

    again = "".join([p async for p in brain.reply("And again", now=NOW)])
    assert sm.SAID_SUMMARY_NOTICE not in again


async def test_stop_before_the_notice_saves_nothing(memory):
    client = FakeClient([["One."], ["Two."]], notes=[NOTE])
    brain, summariser, store = build(memory, client, notice_given=False)
    await chat(brain)
    brain.reset()
    await settle(summariser)
    assert await brain.handle_summary_command("off") == sm.SAID_SUMMARY_OFF
    assert not summariser.has_held() and rows(memory) == []
    assert await store.enabled() is False

    # off persists across a "restart" and nothing more is saved
    client2 = FakeClient([["One."], ["Two."]], notes=[NOTE])
    brain2, summariser2, _ = build(memory, client2)
    await chat(brain2)
    brain2.reset()
    await settle(summariser2)
    assert client2.note_requests == [] and rows(memory) == []


async def test_stop_during_the_call_saves_nothing(memory):
    gate = asyncio.Event()

    class Gated(FakeClient):
        async def _create(self, **params):
            await gate.wait()
            return await super()._create(**params)

    client = Gated([["One."], ["Two."]], notes=[NOTE])
    brain, summariser, _ = build(memory, client)
    await chat(brain)
    brain.reset()
    await asyncio.sleep(0.01)
    await brain.handle_summary_command("off")
    gate.set()
    await settle(summariser)
    assert rows(memory) == []


async def test_start_turns_it_on_and_skips_the_notice(memory):
    client = FakeClient([["One."], ["Two."]], notes=[NOTE])
    brain, summariser, store = build(memory, client, notice_given=False)
    await brain.handle_summary_command("off")
    assert await brain.handle_summary_command("on") == sm.SAID_SUMMARY_ON
    await chat(brain)
    brain.reset()
    await settle(summariser)
    assert rows(memory) == [(NOTE,)] and not summariser.has_held()


async def test_forget_deletes_everything_and_says_so_after(memory):
    client = FakeClient()
    brain, _, store = build(memory, client)
    await store.add("one")
    await store.add("two")
    assert await brain.handle_summary_command("forget") == sm.SAID_SUMMARY_FORGOT
    assert rows(memory) == [] and await store.newest(1000) == []
    assert await brain.handle_summary_command("forget") == sm.SAID_SUMMARY_NONE


async def test_forget_failure_is_spoken(memory):
    client = FakeClient()
    brain, summariser, _ = build(memory, client)

    async def boom():
        raise RuntimeError("disk")

    summariser.forget = boom
    assert await brain.handle_summary_command("forget") == sm.SAID_SUMMARY_FAILED


async def test_old_notes_are_still_read_after_stop(memory):
    client = FakeClient([["Hi."]])
    brain, _, store = build(memory, client)
    await store.add(NOTE)
    await brain.handle_summary_command("off")
    async for _ in brain.reply("Hello", now=NOW):
        pass
    assert NOTE in client.requests[0]["messages"][-1]["content"]


# --- the setting is off ---

async def test_feature_off_means_nothing_read_written_or_promised():
    client = FakeClient([["Hi."]])
    brain = Brain(client, model="claude-opus-5-5")
    async for _ in brain.reply("Hello", now=NOW):
        pass
    assert "Earlier chats" not in client.requests[0]["system"][0]["text"]
    brain.reset()
    await brain.close()
    assert await brain.handle_summary_command("on") == sm.SAID_SUMMARY_DISABLED
    assert await brain.handle_summary_command("forget") == sm.SAID_SUMMARY_DISABLED
    assert await brain.handle_summary_command("off") == sm.SAID_SUMMARY_OFF
    assert brain._idle_handle is None


def test_new_settings(monkeypatch):
    monkeypatch.setenv("ARVEX_SUMMARIES_ENABLED", "false")
    monkeypatch.setenv("ARVEX_SUMMARY_BUDGET_CHARS", "99999")
    monkeypatch.setenv("ARVEX_SUMMARY_IDLE_MINUTES", "5")
    settings = Settings.from_env(env_file=None)
    assert settings.summaries_enabled is False
    assert settings.summary_budget_chars == 2000 and settings.summary_idle_minutes == 5


def test_migration_adds_the_summary_table(tmp_path):
    with Store(tmp_path / "a.db") as store:
        store.execute("INSERT INTO summary (text, created_at) VALUES ('t', '2026-10-25T09:30:00')")
        assert [tuple(r) for r in store.execute("SELECT id, text, created_at FROM summary")] == [
            (1, "t", "2026-10-25T09:30:00")]


# --- spoken commands ---

@pytest.mark.parametrize("text,expected", [
    ("stop keeping notes", "off"),
    ("ARVEX, stop keeping summaries", "off"),
    ("Stop keeping notes of our chats.", "off"),
    ("please stop summarising our chats", "off"),
    ("don't keep notes of our chats", "off"),
    ("Don't save our chats", "off"),
    ("start keeping notes", "on"),
    ("Start keeping summaries.", "on"),
    ("keep notes of our chats again", "on"),
    ("carry on keeping notes", "on"),
    ("forget our past conversations", "forget"),
    ("Arvex, forget our past chats.", "forget"),
    ("delete our old chats", "forget"),
    ("clear our past conversations", "forget"),
    ("do you keep notes of our chats?", None),
    ("what happens if I say stop keeping notes", None),
    ("how do I forget our past conversations", None),
    ("why did you stop keeping summaries", None),
    ("forget that", None),
    ("forget my dentist appointment", None),
    ("forget everything", None),
    ("clear the history", None),
    ("start a new conversation", None),
    ("I was thinking you could stop keeping notes of our chats at some point", None),
    ("", None),
])
def test_summary_command(text, expected):
    assert summary_command(text) == expected


# --- review fixes (#96) ---

async def test_forget_drops_the_open_chat_so_no_note_is_written(memory):
    client = FakeClient([["One."], ["Two."]], notes=[NOTE])
    brain, summariser, _ = build(memory, client)
    await chat(brain)
    await brain.handle_summary_command("forget")
    assert brain.history == []
    brain.reset()
    await brain.close()
    await settle(summariser)
    assert client.note_requests == [] and rows(memory) == []


async def test_interrupted_notice_saves_nothing_and_is_repeated(memory):
    client = FakeClient([["One."], ["Two."], ["Fine."], ["Fine."]], notes=[NOTE])
    brain, summariser, _ = build(memory, client, notice_given=False)
    await chat(brain)
    brain.reset()
    await settle(summariser)

    stream = brain.reply("Hello again", now=NOW)
    async for part in stream:
        if sm.SAID_SUMMARY_NOTICE in part:
            break  # the reply is cut off while the notice is handed on
    await stream.aclose()
    assert rows(memory) == [] and summariser.has_held()
    assert await summariser.store.notice_given() is False

    spoken = "".join([p async for p in brain.reply("Once more", now=NOW)])
    assert spoken.endswith(sm.SAID_SUMMARY_NOTICE)
    assert rows(memory) == [(NOTE,)]


async def test_forget_between_the_epoch_check_and_the_save(memory):
    client = FakeClient([["One."], ["Two."]], notes=[NOTE])
    brain, summariser, store = build(memory, client)
    original = store.notice_given

    async def slow_notice():
        result = await original()
        await summariser.forget()  # "forget" lands in the gap
        return result

    store.notice_given = slow_notice
    await chat(brain)
    brain.reset()
    await settle(summariser)
    assert rows(memory) == [] and not summariser.has_held()
