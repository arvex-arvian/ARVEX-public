import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from arvex import usage
from arvex.usage import API, CHAT, FREE, MAX, WORK, UsageLedger, api_cost, period_start

NOW = datetime(2026, 10, 27, 20, 0, tzinfo=timezone(timedelta(hours=11)))


def run(coro):
    return asyncio.run(coro)


def test_api_cost_uses_the_price_table():
    # Sonnet 5.5: $2 in, $10 out per million; cache reads a tenth, cache writes 1.25 times.
    cost = api_cost("claude-sonnet-5-5", input_tokens=1_000_000, output_tokens=100_000,
                    cache_read=1_000_000, cache_write=1_000_000)
    assert cost == pytest.approx(2.0 + 1.0 + 0.2 + 2.5)


def test_unknown_model_is_counted_high_not_free():
    assert api_cost("claude-new-thing", input_tokens=1_000_000) == pytest.approx(4.0)


def test_record_and_summary_per_source(tmp_path):
    ledger = UsageLedger(tmp_path / "usage.jsonl")
    assert run(ledger.record(source=API, kind=CHAT, model="claude-sonnet-5-5",
                             input_tokens=1000, output_tokens=200, now=NOW))
    assert run(ledger.record(source=MAX, kind=WORK, model="claude-opus-5-5", cost_usd=0.75, seconds=42, now=NOW))
    assert run(ledger.record(source=FREE, kind=CHAT, model="qwen2.5:3b", input_tokens=500, cost_usd=9.0, now=NOW))
    s = ledger.summary(NOW - timedelta(hours=1))
    assert s.calls == 3
    assert s.sources[API].cost_usd == pytest.approx(api_cost("claude-sonnet-5-5", 1000, 200))
    assert s.sources[MAX].cost_usd == pytest.approx(0.75)
    assert s.sources[MAX].seconds == pytest.approx(42)
    assert s.sources[FREE].cost_usd == 0.0  # free is always free, whatever was passed
    assert s.share(MAX) == pytest.approx(1 / 3)


def test_summary_leaves_out_older_calls(tmp_path):
    ledger = UsageLedger(tmp_path / "usage.jsonl")
    run(ledger.record(source=API, kind=CHAT, model="claude-sonnet-5-5", output_tokens=10,
                      now=NOW - timedelta(days=2)))
    run(ledger.record(source=API, kind=CHAT, model="claude-sonnet-5-5", output_tokens=10, now=NOW))
    assert ledger.summary(period_start("today", NOW)).calls == 1
    assert ledger.summary(period_start("month", NOW)).calls == 2


def test_only_numbers_are_stored(tmp_path):
    ledger = UsageLedger(tmp_path / "usage.jsonl")
    run(ledger.record(source=API, kind=CHAT, model="claude-sonnet-5-5", input_tokens=5, now=NOW))
    entry = json.loads((tmp_path / "usage.jsonl").read_text())
    assert set(entry) == {"time", "source", "kind", "model", "tokens", "cost_usd", "seconds"}


def test_corrupt_lines_are_skipped(tmp_path):
    path = tmp_path / "usage.jsonl"
    path.write_text('not json\n{"time": "2026-10-27T19:00:00+11:00", "source": "nope"}\n'
                    '{"time": "bad", "source": "api"}\n{"time": "2026-10-27T19:00:00+11:00", "source": "api", '
                    '"cost_usd": "x"}\n')
    ledger = UsageLedger(path)
    run(ledger.record(source=API, kind=CHAT, model="claude-sonnet-5-5", output_tokens=10, now=NOW))
    assert ledger.summary(NOW - timedelta(days=1)).calls == 1


def test_file_moves_aside_when_full_and_both_are_read(tmp_path):
    ledger = UsageLedger(tmp_path / "usage.jsonl", max_bytes=200)
    for _ in range(6):
        run(ledger.record(source=API, kind=CHAT, model="claude-sonnet-5-5", output_tokens=10, now=NOW))
    assert ledger.old_path.exists()
    assert (tmp_path / "usage.jsonl").stat().st_size < 400
    assert 0 < ledger.summary(NOW - timedelta(days=1)).calls <= 6


def test_a_failed_write_never_raises(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    ledger = UsageLedger(blocker / "usage.jsonl")  # parent is a file: the write fails
    assert run(ledger.record(source=API, kind=CHAT, model="claude-sonnet-5-5", now=NOW)) is False


def test_bad_source_or_kind_is_not_written(tmp_path):
    ledger = UsageLedger(tmp_path / "usage.jsonl")
    assert run(ledger.record(source="other", kind=CHAT, model="m", now=NOW)) is False
    assert run(ledger.record(source=API, kind="other", model="m", now=NOW)) is False
    assert not (tmp_path / "usage.jsonl").exists()


def test_record_api_usage_reads_the_usage_object(tmp_path):
    ledger = UsageLedger(tmp_path / "usage.jsonl")
    u = SimpleNamespace(input_tokens=100, output_tokens=50, cache_read_input_tokens=1000)  # no cache writes field
    assert run(ledger.record_api_usage("claude-sonnet-5-5", u))
    assert run(ledger.record_api_usage("claude-sonnet-5-5", None)) is False
    entry = json.loads((tmp_path / "usage.jsonl").read_text())
    assert entry["tokens"] == {"in": 100, "out": 50, "cache_read": 1000, "cache_write": 0}


def test_period_start():
    assert period_start("today", NOW).hour == 0
    assert period_start("week", NOW).weekday() == 0
    assert period_start("month", NOW).day == 1
    with pytest.raises(ValueError):
        period_start("year", NOW)


def test_tests_never_touch_the_real_ledger():
    assert usage.ledger.path != usage.DEFAULT_PATH


class _StreamWithUsage:
    def __init__(self, model):
        self.model = model

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def __aiter__(self):
        async def gen():
            text = SimpleNamespace(type="text_delta", text="Certainly.")
            yield SimpleNamespace(type="content_block_delta", delta=text)
        return gen()

    async def get_final_message(self):
        return SimpleNamespace(stop_reason="end_turn", stop_details=None, content=[], model=self.model,
                               usage=SimpleNamespace(input_tokens=1200, output_tokens=30))


class _Client:
    def __init__(self, served):
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=lambda **params: _StreamWithUsage(served)))


@pytest.mark.parametrize("served,counted", [(None, "claude-sonnet-5-5"), ("claude-opus-5-5", "claude-opus-5-5")])
async def test_brain_counts_each_reply_as_api_chat(served, counted):
    from arvex.brain import Brain

    brain = Brain(_Client(served), model="claude-sonnet-5-5")
    assert "".join([p async for p in brain.reply("Hello")]) == "Certainly."
    await usage.ledger.flush()
    (entry,) = usage.ledger.read()
    assert (entry["source"], entry["kind"], entry["model"]) == (API, CHAT, counted)
    assert entry["cost_usd"] == pytest.approx(api_cost(counted, 1200, 30), abs=1e-6)


def test_dated_model_names_are_priced_by_their_family():
    assert api_cost("claude-sonnet-5-5-20261001", output_tokens=1_000_000) == pytest.approx(10.0)
    assert api_cost("claude-haiku-5-5-latest", output_tokens=1_000_000) == pytest.approx(0.5)
    assert api_cost("claude-sonnet-5-50", output_tokens=1_000_000) == pytest.approx(20.0)  # not a prefix match


def test_odd_usage_fields_count_as_zero(tmp_path):
    from unittest.mock import MagicMock

    ledger = UsageLedger(tmp_path / "usage.jsonl")
    odd = SimpleNamespace(input_tokens=None, output_tokens=MagicMock(), cache_read_input_tokens=-5,
                          cache_creation_input_tokens=True)
    assert run(ledger.record_api_usage("claude-sonnet-5-5", odd))
    assert run(ledger.record_api_usage("claude-sonnet-5-5", MagicMock()))
    for entry in ledger.read():
        assert entry["cost_usd"] == 0.0 and set(entry["tokens"].values()) == {0}


def test_record_soon_without_a_loop_does_nothing(tmp_path):
    ledger = UsageLedger(tmp_path / "usage.jsonl")
    ledger.record_api_usage_soon("claude-sonnet-5-5", SimpleNamespace(output_tokens=5))
    assert ledger.read() == []


async def test_each_response_in_a_tool_loop_is_counted(monkeypatch):
    from arvex.brain import Brain
    from arvex.tools import Tool, ToolRegistry, ToolResult

    from .fakes import FakeClient, FakeStream, tool_round, tool_use

    real = FakeStream.get_final_message

    async def with_usage(self):
        final = await real(self)
        final.usage = SimpleNamespace(input_tokens=10, output_tokens=5)
        return final

    monkeypatch.setattr(FakeStream, "get_final_message", with_usage)

    class Echo(Tool):
        name = "echo"
        description = "Echo."
        input_schema = {"type": "object", "properties": {}}

        async def run(self, args, ctx):
            return ToolResult("ok")

    registry = ToolRegistry()
    registry.register(Echo())
    brain = Brain(FakeClient([tool_round(tool_use("t1", "echo")), ["Done."]]), model="claude-sonnet-5-5",
                  tools=registry)
    assert "".join([p async for p in brain.reply("echo please")]) == "Done."
    await usage.ledger.flush()
    assert len(usage.ledger.read()) == 2  # one line per streamed response
