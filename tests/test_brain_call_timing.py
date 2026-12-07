"""Claude's time to first token per call, and the call count, in the Turn timing line (#1962). Fake clock only."""

import logging

import pytest

from arvex import glitches_rules
from arvex.assistant_parts.types import TurnTiming, claude_note, turn_note
from arvex.brain import Brain
from arvex.skills.reply_speed import parse_line
from arvex.tools import ToolRegistry

from .fakes import FakeClient, FakeStream, tool_use
from .test_tools import NOW, Echo


class Clock:
    def __init__(self):
        self.now = 50.0

    def __call__(self):
        return self.now


class Late(FakeStream):
    """A stream whose first event comes `wait` seconds after it was opened, on the fake clock."""

    def __init__(self, clock, wait, chunks, **kw):
        super().__init__(chunks, **kw)
        self.clock, self.wait = clock, wait

    def __aiter__(self):
        events = super().__aiter__()

        async def gen():
            self.clock.now += self.wait
            async for event in events:
                yield event
        return gen()


def make(clock, replies):
    registry = ToolRegistry()
    registry.register(Echo())
    client = FakeClient(replies)
    brain = Brain(client, model="claude-opus-5-5", tools=registry, web_search=False)
    brain.monotonic = clock
    return brain


async def say(brain, text="Turn it up"):
    return "".join([p async for p in brain.reply(text, now=NOW)])


async def test_each_call_is_timed_including_one_that_only_asks_for_a_tool():
    clock = Clock()
    asks = Late(clock, 0.9, [], stop_reason="tool_use", content=[tool_use("t1", "echo", word="up")])
    brain = make(clock, [asks, Late(clock, 1.4, ["Done."])])
    assert await say(brain) == "Done."
    assert brain.last_turn_calls == pytest.approx([0.9, 1.4])


async def test_a_call_that_sent_nothing_counts_with_no_time_and_the_next_turn_starts_clean():
    clock = Clock()
    brain = make(clock, [Late(clock, 2.0, []), Late(clock, 0.5, ["Hi."])])
    await say(brain)
    assert brain.last_turn_calls == [None]
    await say(brain, "Hello")
    assert brain.last_turn_calls == pytest.approx([0.5])


async def test_a_failed_call_keeps_its_entry():
    clock = Clock()
    brain = make(clock, [Late(clock, 0.3, ["Hel"], error=ConnectionError("dropped"))])
    with pytest.raises(ConnectionError):
        await say(brain)
    assert brain.last_turn_calls == pytest.approx([0.3])


def test_the_note_names_each_call_and_the_count():
    assert claude_note([]) == ""
    assert claude_note([0.94, 1.38]) == ", claude 0.9/1.4 s, calls 2"
    assert claude_note([None]) == ", claude - s, calls 1"


def test_the_turn_timing_line_ends_with_the_calls_and_still_reads_back(caplog):
    timing = TurnTiming(heard=10.0, transcribed=10.4, calls=lambda: [0.9, 1.4])
    timing.first_words = 11.2
    with caplog.at_level(logging.INFO, logger="arvex.assistant"):
        timing.log_voice()
    record = next(r for r in caplog.records if r.getMessage().startswith("Turn timing"))
    message = record.getMessage()
    assert message.endswith(", claude 0.9/1.4 s, calls 2")
    assert record.msg == glitches_rules.TURN_TIMING  # the glitch watcher still knows the line
    turn = parse_line(f"2026-11-23 11:31:14,000 INFO  arvex.assistant: {message}")
    assert turn is not None and (turn.text, turn.reply) == (0.4, 1.2)


def test_calls_after_the_voice_started_get_one_line_at_the_end(caplog):
    calls = [0.9]
    timing = TurnTiming(heard=10.0, transcribed=10.4, calls=lambda: list(calls))
    with caplog.at_level(logging.INFO, logger="arvex.assistant"):
        timing.log_voice()  # the filler spoke during the first call
        timing.log_calls()
        assert "Claude calls this turn" not in caplog.text  # nothing new: no second line
        calls.append(1.4)
        timing.log_calls()
    assert "Claude calls this turn: claude 0.9/1.4 s, calls 2" in caplog.text


def test_a_turn_with_no_claude_call_keeps_the_old_line(caplog):
    timing = TurnTiming(heard=None, transcribed=None)
    with caplog.at_level(logging.INFO, logger="arvex.assistant"):
        timing.log_voice()
    message = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("Turn timing"))
    assert message.endswith(" s") and "claude" not in message and "router" not in message and "kind" not in message


def test_the_note_names_the_router_time_and_the_turn_kind_only_when_they_happened():
    assert turn_note(None, None) == ""
    assert turn_note(12, None) == ", router 12 ms"
    assert turn_note(0, "chat") == ", router 0 ms, kind chat"  # a router that ran in under 1 ms still shows
    assert turn_note(None, "tools") == ", kind tools"


@pytest.mark.parametrize("line, text, reply", [
    ("Turn timing (from the end of your pause): text 1.5 s, reply 8.4 s, voice 9.0 s", 1.5, 8.4),  # before #1962
    ("Turn timing (from the end of your pause): text 0.4 s, reply 1.2 s, voice 1.8 s, claude 0.9/1.4 s, calls 2",
     0.4, 1.2),
    ("Turn timing (from the end of your pause): text 0.4 s, reply 1.2 s, voice 1.8 s, router 3 ms, kind tools,"
     " claude 0.9/1.4 s, calls 2", 0.4, 1.2),
])
def test_old_claude_only_and_full_lines_all_read_back(line, text, reply):
    turn = parse_line(f"2026-11-23 11:31:14,000 INFO  arvex.assistant: {line}")
    assert turn is not None and (turn.text, turn.reply) == (text, reply)


def test_the_full_line_has_the_router_and_kind_before_the_calls_and_the_glitch_watcher_still_knows_it(caplog):
    timing = TurnTiming(heard=10.0, transcribed=10.4, calls=lambda: [0.9], router_ms=lambda: 3, kind=lambda: "chat")
    timing.first_words = 11.2
    with caplog.at_level(logging.INFO, logger="arvex.assistant"):
        timing.log_voice()
    record = next(r for r in caplog.records if r.getMessage().startswith("Turn timing"))
    assert record.getMessage().endswith(", router 3 ms, kind chat, claude 0.9 s, calls 1")
    assert record.msg == glitches_rules.TURN_TIMING and len(record.args) == 5  # the rules read the first four
    turn = parse_line(f"2026-11-23 11:31:14,000 INFO  arvex.assistant: {record.getMessage()}")
    assert turn is not None and (turn.text, turn.reply) == (0.4, 1.2)


async def test_the_brain_names_the_turn_kind_and_a_turn_without_claude_has_none():
    clock = Clock()
    asks = Late(clock, 0.9, [], stop_reason="tool_use", content=[tool_use("t1", "echo", word="up")])
    brain = make(clock, [Late(clock, 0.4, ["Hello, Dilshan."]), asks, Late(clock, 1.4, ["Done."])])
    await say(brain, "Hello!")
    assert brain.last_turn_kind == "chat"
    await say(brain)
    assert brain.last_turn_kind == "tools"
    brain.client = None  # no key: Claude isn't asked, so the turn has no kind
    await say(brain, "Hello!")
    assert brain.last_turn_kind is None
