"""The daily log (#1120): consent, redaction, local search, delete, expiry. No mic, speakers or API key."""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import sqlite3
from unittest.mock import AsyncMock

import pytest
from aiohttp.test_utils import TestClient, TestServer

from arvex import daylog as dl
from arvex.assistant import Assistant, Event
from arvex.brain import DAYLOG_OFF_PROMPT, DAYLOG_ON_PROMPT, Brain
from arvex.hub import UIHub
from arvex.memory import SAID_WIPE_CANCELLED, MemoryStore
from arvex.server import create_app
from arvex.skills import SkillContext, Turn
from arvex.skills.daily_log import DailyLogSkill
from arvex.store import Store, _migration_8
from arvex.tools import Tier, ToolRegistry
from arvex.training_files import TRAIN_FILE, training_dir, write
from arvex.vault.redact import REDACTOR

from .fakes import FakeBrain, FakeClient, FakeSynth, RecordingHub, tool_round, tool_use
from .test_assistant import wait_for
from .test_untrusted import Action

TODAY = dt.date(2026, 11, 6)  # a Friday
NOW = dt.datetime(2026, 11, 6, 15, 0)


@pytest.fixture
def memory(tmp_path):
    store = MemoryStore(Store(tmp_path / "arvex.db"))
    yield store
    store.close()


def make_log(memory, keep_days=90):
    return dl.DayLog(memory.store, memory.run, keep_days, clock=lambda: NOW)


async def add_row(memory, at: str, user: str, reply: str = "Done.", tools: str = "[]"):
    await memory.run(lambda: memory.store.execute(
        "INSERT INTO daylog (at, day, source, user_text, reply_text, tools) VALUES (?, ?, 'voice', ?, ?, ?)",
        (at, at[:10], user, reply, tools)))


async def rows(memory):
    return await memory.run(lambda: [dict(r) for r in memory.store.execute("SELECT * FROM daylog ORDER BY id")])


async def meta(memory):
    found = await memory.run(lambda: memory.store.execute("SELECT value FROM meta WHERE key = 'daylog_enabled'"))
    return found[0][0] if found else None


class ToolBrain(FakeBrain):
    """A brain that says which tools ran, like Brain.last_turn_tools."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.last_turn_tools: list[str] = []
        self.daylog_on = None
        self.guest_history: list = []

    async def reply(self, text, **kwargs):
        self.last_turn_tools = ["get_time"]
        async for piece in super().reply(text):
            yield piece


@pytest.fixture
async def office(memory):
    hub, brain = RecordingHub(), ToolBrain()
    skill = DailyLogSkill(today=lambda: TODAY)
    ctx =SkillContext(hub=hub, memory=memory)
    assert skill.setup(ctx)
    skill.log._clock = lambda: NOW
    assistant = Assistant(hub, brain, FakeSynth(), follow_up_seconds=0, memory=memory, skills=[skill],
                          skill_context=ctx)
    task = asyncio.create_task(assistant.run())
    await wait_for(lambda: hub.states() == ["idle"])
    await wait_for(lambda: skill._enabled is not None)

    async def say(text):
        before = len(hub.states())
        assistant.ask(text)
        await wait_for(lambda: len(hub.states()) > before and hub.states()[-1] == "idle")
        await skill.log.drain()
        return [m["text"] for m in hub.of_type("transcript") if m["role"] == "assistant" and m["final"]][-1]

    yield assistant, hub, brain, skill, say
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    await skill.close()


# --- the command matcher ---

@pytest.mark.parametrize("text,kind", [
    ("Arvex, start keeping a daily log.", "on"), ("keep a daily log", "on"), ("Turn on the daily log", "on"),
    ("switch the daily log on", "on"), ("daily log on", "on"), ("start logging our chats", "on"),
    ("Stop keeping a daily log", "off"), ("turn off the daily log", "off"), ("daily log off", "off"),
    ("stop logging our chats", "off"),
    ("what did we talk about yesterday?", "search"), ("What did we say about the VPN last week?", "search"),
    ("when did we talk about the VPN", "search"), ("search the log for the VPN", "search"),
    ("what's in the log for Monday?", "search"), ("what did we talk about on the 3rd of November", "search"),
    ("forget today's log", "forget_day"), ("delete today's log", "forget_day"),
    ("delete the log for yesterday", "forget_day"), ("clear the log for Monday", "forget_day"),
    ("clear yesterday's log", "forget_day"),
    ("delete the whole log", "wipe"), ("delete the daily log", "wipe"), ("wipe the daily log", "wipe"),
    ("forget the whole log", "wipe"),
])
def test_commands(text, kind):
    assert dl.log_command(text)[0] == kind


@pytest.mark.parametrize("text", [
    "do you keep a daily log?", "what's the daily log?", "I keep a daily log in Notion", "log me in",
    "log the time", "stop keeping notes", "stop", "how do I stop the daily log?", "what did you say?",
    "what were we talking about?", "what do you remember about me?", "talk about the VPN", "forget that",
    "delete the log for the build", "forget everything", "what did we talk about",
])
def test_not_commands(text):
    command = dl.log_command(text)
    if command is not None:  # a search with nothing to look for is not one either
        assert command[0] == "search" and dl.split_search(command[1] or "", text) is None


@pytest.mark.parametrize("rest,day,topic", [
    ("yesterday", "yesterday", ""), ("on monday", "monday", ""), ("the vpn last week", None, "the vpn"),
    ("the vpn on monday", "monday", "the vpn"), ("on the 3rd of november", "the 3rd of november", ""),
    ("the boiler", None, "the boiler"),
])
def test_split_search(rest, day, topic):
    search = dl.split_search(rest)
    assert (search.day_text, search.topic) == (day, topic)


def test_split_search_with_nothing_to_find():
    assert dl.split_search("then") is None
    assert dl.split_search("it") is None


@pytest.mark.parametrize("said,day", [
    ("today", TODAY), ("yesterday", dt.date(2026, 11, 5)), ("monday", dt.date(2026, 11, 2)),
    ("on monday", dt.date(2026, 11, 2)), ("friday", dt.date(2026, 10, 30)),  # the last one, not today
    ("the 3rd of november", dt.date(2026, 11, 3)), ("november 3rd", dt.date(2026, 11, 3)),
    ("third of november", dt.date(2026, 11, 3)), ("twenty first of may", dt.date(2026, 5, 21)),
    ("30th november", dt.date(2026, 11, 30)), ("the 31st of february", None), ("the build", None),
])
def test_parse_day(said, day):
    assert dl.parse_day(said, TODAY) == day


def test_spoken_dates_and_times():
    assert dl.spoken_day(TODAY, TODAY) == "today"
    assert dl.spoken_day(dt.date(2026, 11, 5), TODAY) == "yesterday"
    assert dl.spoken_day(dt.date(2026, 11, 2), TODAY) == "Monday"
    assert dl.spoken_day(dt.date(2026, 10, 3), TODAY) == "the 3rd of October"
    assert dl.spoken_day(dt.date(2025, 12, 22), TODAY) == "the 22nd of December 2025"
    assert dl.spoken_time(dt.datetime(2026, 1, 1, 16, 0)) == "4 pm"
    assert dl.spoken_time(dt.datetime(2026, 1, 1, 9, 30)) == "9:30 am"
    assert dl.spoken_time(dt.datetime(2026, 1, 1, 0, 5)) == "12:05 am"


def test_gist_strips_stamps_links_code_and_cuts_at_a_word():
    assert dl.gist('[Monday 02 November 2026, 16:00] "check" https://x.example/a the `rm -rf` VPN') == "check the VPN"
    long = "word " * 40
    cut = dl.gist(long)
    assert len(cut) <= dl.GIST_CHARS and cut.endswith("word")


def entry(i, at, user):
    return dl.LogEntry(i, at, user, "ok", ())


def test_spoken_results():
    search = dl.Search(None, "vpn", False)
    one = [entry(1, "2026-11-02T16:00:00", "can you check why the VPN keeps dropping")]
    assert dl.spoken_results(one, 1, TODAY, search) == (
        "On Monday at 4 pm, you said, can you check why the VPN keeps dropping.")
    two = [*one, entry(2, "2026-11-05T09:30:00", "turn the VPN off")]
    assert dl.spoken_results(two, 2, TODAY, search) == (
        "I found 2 chats. On Monday at 4 pm, you said, can you check why the VPN keeps dropping. "
        "Yesterday at 9:30 am, you said, turn the VPN off.")
    many = [entry(i, "2026-11-05T22:00:00", f"thing {i}") for i in range(14)]
    said = dl.spoken_results(many, 14, TODAY, dl.Search("yesterday", "", False), dt.date(2026, 11, 5))
    assert said.startswith("I found 14 chats. The latest: Yesterday at 10 pm, you said, thing 0.")
    assert said.count("you said") == 3 and said.endswith("The rest are on the memory page.")
    assert dl.spoken_results(many, 14, TODAY, search, phone=True).endswith("on the memory page at the PC.")


def test_nothing_found_lines():
    monday = dt.date(2026, 11, 2)
    assert dl.spoken_results([], 0, TODAY, dl.Search(None, "boiler", False)) == dl.SAID_DAYLOG_NOTHING_TOPIC
    assert dl.spoken_results([], 0, TODAY, dl.Search("monday", "", False), monday) == "Nothing in the log for Monday."
    assert dl.spoken_results([], 0, TODAY, dl.Search("monday", "vpn", False), monday) == (
        "Nothing in the log about that on Monday.")


# --- redaction ---

def test_clean_turn_masks_tokens_and_skips_secrets():
    assert dl.clean_turn("mail bob@example.com about lunch") == "mail [masked] about lunch"
    assert dl.clean_turn("my wifi password is hunter2") is None
    assert dl.clean_turn("card 4111 1111 1111 1111") is None
    assert dl.clean_turn("what's the weather?") == "what's the weather?"


def test_clean_turn_drops_a_saved_vault_value():
    REDACTOR.learn("Tr0ub4dor&3xyz")
    try:
        assert dl.clean_turn("type Tr0ub4dor&3xyz in the box") is None  # masked to [secret], then left out
    finally:
        REDACTOR.clear()


# --- the store ---

async def test_off_by_default_writes_nothing(memory):
    daylog = make_log(memory)
    assert not await daylog.enabled()
    assert daylog.record_soon("hello", "Hi.", [], "voice")  # queued, but the switch is read on the worker
    await daylog.drain()
    assert await rows(memory) == []


async def test_record_keeps_words_reply_tools_and_time(memory):
    daylog = make_log(memory)
    await daylog.set_enabled(True)
    daylog.record_soon("what time is it", "It's 3 pm.", ["get_time"], "typed")
    await daylog.drain()
    [row] = await rows(memory)
    assert (row["at"], row["day"], row["source"]) == ("2026-11-06T15:00:00", "2026-11-06", "typed")
    assert (row["user_text"], row["reply_text"], row["tools"]) == ("what time is it", "It's 3 pm.", '["get_time"]')


async def test_secret_turn_is_skipped_and_logged_without_text(memory, caplog):
    daylog = make_log(memory)
    await daylog.set_enabled(True)
    with caplog.at_level(logging.DEBUG, logger="arvex.daylog"):
        assert not daylog.record_soon("my wifi password is hunter2", "Noted.", [], "voice")
        assert not daylog.record_soon("hello", "Your API key is sk-abc123", [], "voice")  # the reply counts too
    await daylog.drain()
    assert await rows(memory) == []
    assert daylog.skipped == 2
    assert "hunter2" not in caplog.text and "sk-abc" not in caplog.text


async def test_a_database_error_is_logged_without_chat_text(memory, caplog):
    async def broken(fn):
        raise sqlite3.OperationalError("database is locked: what did the doctor say")

    daylog = dl.DayLog(memory.store, broken, clock=lambda: NOW)
    with caplog.at_level(logging.DEBUG):
        assert daylog.record_soon("what did the doctor say", "Rest.", [], "voice")
        await daylog.drain()
        await asyncio.sleep(0)  # the done callback that logs runs on the next loop pass
    assert "OperationalError" in caplog.text
    assert "doctor" not in caplog.text


async def test_search_by_topic_and_day(memory):
    daylog = make_log(memory)
    await add_row(memory, "2026-11-02T16:00:00", "can you check why the VPN keeps dropping")
    await add_row(memory, "2026-11-05T09:30:00", "turn the VPN off", "VPN is off.")
    await add_row(memory, "2026-11-05T10:00:00", "what's the weather", "Sunny.")
    found, total = await daylog.search("the VPN", None)
    assert total == 2
    assert {e.user_text for e in found} == {"turn the VPN off", "can you check why the VPN keeps dropping"}
    found, total = await daylog.search("vpn", dt.date(2026, 11, 2))
    assert total == 1 and found[0].user_text.startswith("can you check")
    found, total = await daylog.search("", dt.date(2026, 11, 5))
    assert total == 2 and [e.user_text for e in found] == ["what's the weather", "turn the VPN off"]  # newest first
    assert await daylog.search("boiler", None) == ([], 0)
    found, _ = await daylog.search("weathers", None)  # plural said, singular kept: a prefix still finds it
    assert found[0].user_text == "what's the weather"


async def test_search_words_cannot_become_fts_syntax(memory):
    daylog = make_log(memory)
    await add_row(memory, "2026-11-05T09:30:00", "turn the VPN off")
    for query in ['vpn" OR *', "NEAR(vpn off)", "vpn*", "-vpn", "user_text:vpn"]:
        found, _ = await daylog.search(query, None)  # never an FTS error, and the plain words still match
        assert [e.user_text for e in found] == ["turn the VPN off"]


async def test_like_fallback_without_fts(memory):
    daylog = make_log(memory)
    await add_row(memory, "2026-11-05T09:30:00", "turn the VPN off")
    await add_row(memory, "2026-01-01T09:30:00", "old VPN chat")  # past the fallback window
    daylog._fts = False
    found, total = await daylog.search("vpn", None)
    assert total == 1 and found[0].user_text == "turn the VPN off"


def test_migration_works_without_fts5():
    class NoFts:
        def __init__(self):
            self.sql = []

        def execute(self, sql, *args):
            if "VIRTUAL TABLE" in sql:
                raise sqlite3.OperationalError("no such module: fts5")
            self.sql.append(sql)

    conn = NoFts()
    _migration_8(conn)
    assert any("CREATE TABLE daylog" in s for s in conn.sql)
    assert not any("TRIGGER" in s for s in conn.sql)


async def test_delete_day_and_all_clear_the_index_and_the_file(memory, tmp_path):
    daylog = make_log(memory)
    await add_row(memory, "2026-11-02T16:00:00", "the zebrafinch question")
    await add_row(memory, "2026-11-05T09:30:00", "turn the VPN off")
    assert await daylog.delete_day(dt.date(2026, 11, 2)) == 1
    assert await daylog.delete_day(dt.date(2026, 11, 2)) == 0
    assert await daylog.search("zebrafinch", None) == ([], 0)
    assert await daylog.delete_all() == 1
    assert await daylog.count() == 0
    assert b"zebrafinch" not in (tmp_path / "arvex.db").read_bytes()  # gone from the file, not just unlinked


async def test_expire_deletes_only_old_days(memory):
    daylog = make_log(memory, keep_days=90)
    await add_row(memory, "2026-08-07T10:00:00", "too old")  # 91 days before TODAY
    await add_row(memory, "2026-08-08T10:00:00", "just kept")  # 90 days
    assert await daylog.expire(TODAY) == 1
    assert [r["user_text"] for r in await rows(memory)] == ["just kept"]


async def test_forget_wipe_and_expiry_reach_the_training_set(memory, tmp_path):
    out = training_dir(tmp_path / "arvex.db")

    def build_set(days):
        write(out, [{"messages": []}], [], days)
        return out / TRAIN_FILE

    daylog = make_log(memory, keep_days=90)
    train = build_set(["2026-11-02"])
    await daylog.delete_day(dt.date(2026, 11, 5))
    assert train.exists()  # a day the set doesn't hold
    await daylog.delete_day(dt.date(2026, 11, 2))
    assert not train.exists()  # even with no log rows left for that day
    train = build_set(["2026-08-07"])  # 91 days before TODAY
    await daylog.expire(TODAY)
    assert not train.exists()
    train = build_set(["2026-11-05"])
    await daylog.delete_all()
    assert not train.exists()


async def test_a_training_file_that_wont_delete_stops_the_forget(memory, tmp_path, monkeypatch):
    write(training_dir(tmp_path / "arvex.db"), [{"messages": []}], [], ["2026-11-02"])
    await add_row(memory, "2026-11-02T16:00:00", "the zebrafinch question")

    def locked(self, missing_ok=False):
        raise PermissionError("in use")

    monkeypatch.setattr("pathlib.Path.unlink", locked)
    with pytest.raises(PermissionError):  # the skill then says it couldn't, and asking again retries
        await make_log(memory).delete_day(dt.date(2026, 11, 2))
    assert len(await rows(memory)) == 1


def test_keep_days_is_clamped():
    assert dl.keep_days(0) == 1 and dl.keep_days(99999) == 3650 and dl.keep_days(30) == 30


# --- by voice, through the assistant ---

async def test_nothing_is_kept_until_the_owner_says_yes(office, memory):
    assistant, hub, brain, skill, say = office
    assert await say("hello there") == "Certainly. Here you are."
    assert await say("start keeping a daily log") == dl.SAID_DAYLOG_ASK.format(days=90)
    assert await meta(memory) is None
    assert await say("yes") == dl.SAID_DAYLOG_ON
    assert await meta(memory) == "1"
    await say("what time is it")
    [row] = await rows(memory)  # not the earlier chat, not the consent turns
    assert row["user_text"] == "what time is it" and row["reply_text"] == "Certainly. Here you are."
    assert row["tools"] == '["get_time"]' and row["source"] == "typed"
    assert brain.daylog_on is True


async def test_declined_or_lapsed_consent_writes_nothing(office, memory):
    assistant, hub, brain, skill, say = office
    await say("keep a daily log")
    assert await say("no thanks") == dl.SAID_DAYLOG_DECLINED
    await say("keep a daily log")
    assert await say("actually, what's the weather like today?") == "Certainly. Here you are."  # goes on as usual
    assert await say("yes") == "Certainly. Here you are."  # too late: the question lapsed
    await say("keep a daily log")
    skill._pending = ("consent", skill._pending[1], skill._pending[2] - 61)  # a minute went by
    assert await say("yes") == "Certainly. Here you are."
    assert await meta(memory) is None
    assert await rows(memory) == []


async def test_the_setting_survives_a_restart(memory):
    await make_log(memory).set_enabled(True)
    skill = DailyLogSkill(today=lambda: TODAY)
    assert skill.setup(SkillContext(hub=UIHub(), memory=memory))
    await wait_for(lambda: skill._enabled is not None)
    assert skill._enabled is True
    assert await skill.run(skill.ctx, ("on", None)) == dl.SAID_DAYLOG_ALREADY_ON
    await skill.close()


async def test_off_stops_writing_at_once(office, memory):
    assistant, hub, brain, skill, say = office
    await say("keep a daily log")
    await say("yes")
    await say("one")
    assert await say("stop keeping a daily log") == dl.SAID_DAYLOG_OFF
    await say("two")
    assert [r["user_text"] for r in await rows(memory)] == ["one"]
    assert await say("daily log off") == dl.SAID_DAYLOG_ALREADY_OFF
    assert brain.daylog_on is False


async def test_search_speaks_and_fills_the_page_without_claude(office, memory):
    assistant, hub, brain, skill, say = office
    await make_log(memory).set_enabled(True)
    await add_row(memory, "2026-11-02T16:00:00", "can you check why the VPN keeps dropping")
    await add_row(memory, "2026-11-05T09:30:00", "turn the VPN off")
    skill._enabled, skill._rows = True, 2
    prompts = len(brain.prompts)
    said = await say("What did we say about the VPN last week?")
    assert said.startswith("I found 2 chats.") and "you said, turn the VPN off" in said
    assert len(brain.prompts) == prompts  # no Claude call, and nothing added to its context
    assert {e["user_text"] for e in hub.daylog_last} == {"turn the VPN off", "can you check why the VPN keeps dropping"}
    panel = hub.of_type("panel")[-1]
    assert panel == {"type": "panel", "name": "memory", "open": True, "view": "log"}  # no chat text on the socket
    assert await say("what did we say about the boiler") == dl.SAID_DAYLOG_NOTHING_TOPIC
    assert await say("what did we talk about on the 30th of November?") == dl.SAID_DAYLOG_FUTURE
    assert len(await rows(memory)) == 2  # searches are not logged


async def test_search_with_no_log_goes_to_claude(office, memory):
    assistant, hub, brain, skill, say = office
    assert await say("what did we talk about yesterday?") == "Certainly. Here you are."
    assert await say("what's in the log for Monday?") == dl.SAID_DAYLOG_NOT_KEPT


async def test_delete_a_day(office, memory):
    assistant, hub, brain, skill, say = office
    await add_row(memory, "2026-11-02T16:00:00", "monday words")
    await add_row(memory, "2026-11-06T09:00:00", "today words")
    hub.daylog_last = [{"user_text": "monday words"}]
    assert await say("Delete the log for Monday.") == "Done, I've deleted the log for Monday."
    assert hub.daylog_last is None  # the page can't show what was just deleted
    assert await say("Delete the log for Monday.") == "There was nothing in the log for Monday."
    assert await say("forget today's log") == "Done, I've deleted the log for today."
    assert await rows(memory) == []


async def test_wipe_needs_yes_do_it(office, memory):
    assistant, hub, brain, skill, say = office
    await make_log(memory).set_enabled(True)
    skill._enabled = True
    await add_row(memory, "2026-11-02T16:00:00", "a")
    await add_row(memory, "2026-11-03T16:00:00", "b")
    await memory.add("My son is called Arvian.")
    assert await say("delete the whole log") == (
        "That will delete all 2 entries in the daily log. Say 'yes, do it' to confirm.")
    assert await say("yes") == SAID_WIPE_CANCELLED
    assert len(await rows(memory)) == 2
    await say("delete the whole log")
    assert await say("yes, do it") == dl.SAID_DAYLOG_WIPED_STILL_ON
    assert await rows(memory) == []
    assert await memory.count() == 1  # the memory facts are untouched
    assert await say("delete the whole log") == dl.SAID_DAYLOG_EMPTY


async def test_commands_need_the_owners_voice_except_off():
    skill = DailyLogSkill()
    assert skill.tier_for(("off", None)) is Tier.SAFE
    assert skill.tier_for(("consent", False)) is Tier.SAFE
    for request in [("on", None), ("search", None), ("forget_day", "monday"), ("wipe", None), ("wipe_yes", None),
                    ("consent", True)]:
        assert skill.tier_for(request) is Tier.CONFIRM


async def test_a_db_failure_is_spoken_plainly(office, memory, caplog):
    assistant, hub, brain, skill, say = office

    async def broken(*_a, **_k):
        raise sqlite3.OperationalError("disk I/O error")

    skill.log.delete_day = broken
    assert await say("delete the log for Monday") == dl.SAID_DAYLOG_FAILED


async def test_guest_turns_are_never_logged(office, memory):
    assistant, hub, brain, skill, say = office
    await say("keep a daily log")
    await say("yes")
    assistant._guest_turn = AsyncMock(return_value=True)
    assistant._log_guest_turn = AsyncMock()
    await say("what's the owner's schedule")
    assert await rows(memory) == []


class Recorder:
    name = "recorder"

    def __init__(self, fail=False):
        self.turns = []
        self.fail = fail

    def on_turn(self):
        pass

    def match(self, text):
        return None

    def after_turn(self, turn):
        if self.fail:
            raise RuntimeError("the doctor said rest")
        self.turns.append(turn)


def test_assistant_hands_on_the_heard_part_of_a_cut_off_reply(caplog):
    broken, recorder = Recorder(fail=True), Recorder()
    brain = ToolBrain()
    assistant = Assistant(RecordingHub(), brain, FakeSynth(), skills=[broken, recorder])
    assistant._turn_trigger, assistant._turn_what = "wake", "brain"
    brain.last_turn_tools = ["get_time"]
    assistant._heard_reply, assistant._turn_reply = ["It's three."], ""
    assistant._after_turn("what time is it", Event("barge"))
    assert recorder.turns == [Turn("what time is it", "It's three.", ("get_time",), "voice", "brain")]
    assert "doctor" not in caplog.text  # a hook that raises is logged by type only, and the others still run
    assistant._turn_trigger, assistant._turn_what, assistant._turn_reply = "remote", "coin", "Heads."
    assistant._after_turn("flip a coin", None)
    assert recorder.turns[-1] == Turn("flip a coin", "Heads.", ("coin",), "phone", "coin")
    assistant._turn_trigger = "internal"  # the kill-switch button is not something the owner said
    assistant._after_turn("emergency stop", None)
    assert len(recorder.turns) == 2


def test_after_turn_skips_its_own_commands():
    skill = DailyLogSkill()
    skill.log = AsyncMock()
    skill._enabled = True
    skill.after_turn(Turn("delete the whole log", "ok", (), "voice", "brain"))  # e.g. held by voice lock
    skill.after_turn(Turn("yes", "Very good.", ("daily_log",), "voice", "daily_log"))
    skill.log.record_soon.assert_not_called()


# --- the brain and the page ---

def test_prompt_line_follows_the_switch():
    brain = Brain(FakeClient(), model="claude-opus-5-5")
    assert "daily log" not in brain.system
    brain.daylog_on = True
    assert DAYLOG_ON_PROMPT.format(user_name="Dilshan") in brain.system
    brain.daylog_on = False
    assert DAYLOG_OFF_PROMPT.format(user_name="Dilshan") in brain.system


async def test_brain_names_the_tools_that_ran():
    registry = ToolRegistry()
    registry.register(Action("get_time", Tier.SAFE))
    client = FakeClient([tool_round(tool_use("t1", "get_time")), ["It's 3."], ["Hi."]])
    brain = Brain(client, model="claude-opus-5-5", tools=registry)
    "".join([p async for p in brain.reply("time?", now=NOW)])
    assert brain.last_turn_tools == ["get_time"]
    "".join([p async for p in brain.reply("hello", now=NOW)])
    assert brain.last_turn_tools == []


async def test_page_endpoint_is_read_only_and_same_origin():
    hub = UIHub()
    hub.daylog_last = [{"id": 1, "at": "2026-11-05T09:30:00", "user_text": "turn the VPN off", "reply_text": "Off."}]
    async with TestClient(TestServer(create_app(hub))) as client:
        res = await client.get("/api/daylog/last")
        assert res.status == 200 and (await res.json())["entries"][0]["user_text"] == "turn the VPN off"
        assert res.headers["Cache-Control"] == "no-store"
        res = await client.get("/api/daylog/last", headers={"Origin": "http://evil.example"})
        assert res.status == 403
        for method in ("DELETE", "POST"):
            res = await client.request(method, "/api/daylog/last")
            assert res.status == 405
        hub.daylog_last = None
        assert (await (await client.get("/api/daylog/last")).json()) == {"entries": []}
