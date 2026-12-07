"""Running cases through a brain (#26): timing, errors that don't crash, timeouts and the stop after three
failures in a row. A fake brain with scripted replies: no network, no key."""

from __future__ import annotations

import asyncio
import itertools

import pytest

from arvex.evals.run import MAX_ERRORS_IN_A_ROW, RunAborted, run, run_case

from .evals_fakes import FakeBrain, ProviderError, case


def _clock(step: float = 0.1):
    ticks = itertools.count()
    return lambda: next(ticks) * step


async def test_a_pass_records_first_token_and_total_time():
    brain = FakeBrain({"hello": ["", "Good ", "morning."]})
    result = await run_case(brain, "SYSTEM", case(max_words=5), clock=_clock())
    assert result.passed and result.failed == [] and result.error is None
    # start 0.0, first visible piece 0.1 (the empty one doesn't count), end 0.2
    assert result.ttft_ms == pytest.approx(100) and result.total_ms == pytest.approx(200)
    assert result.reply == "Good morning."
    assert brain.asked == [("SYSTEM", [{"role": "user", "content": "hello"}])]


async def test_a_fail_lists_the_broken_rules():
    result = await run_case(FakeBrain({"hello": "**Hi**"}), "S", case(plain_speech=True))
    assert not result.passed and result.failed == ["plain_speech"]


async def test_a_provider_error_is_an_error_not_a_crash():
    result = await run_case(FakeBrain({"hello": ProviderError("Fake didn't answer (ClientError)")}), "S", case())
    assert not result.passed and result.failed == ["error"]
    assert result.error == "Fake didn't answer (ClientError)" and result.ttft_ms is None


async def test_a_hung_brain_times_out():
    class Hung(FakeBrain):
        async def stream(self, system, messages, max_tokens=1024):
            await asyncio.sleep(30)
            yield "never"

    result = await run_case(Hung({}), "S", case(), seconds=0.05)
    assert result.error == "no answer within 0.05 s" and not result.passed


async def test_the_reply_kept_is_cut_to_500_chars():
    result = await run_case(FakeBrain({"hello": "word " * 300}), "S", case())
    assert len(result.reply) <= 500


async def test_run_goes_through_every_case_in_order_and_reports_progress():
    brain = FakeBrain({"a": "Paris.", "b": ProviderError("down"), "c": "Four."})
    seen = []
    results = await run(brain, "S", [case("1", say="a"), case("2", say="b"), case("3", say="c")],
                        progress=seen.append)
    assert [r.id for r in results] == ["1", "2", "3"] == [r.id for r in seen]
    assert [r.passed for r in results] == [True, False, True]


async def test_three_errors_in_a_row_stop_the_run_with_one_line():
    brain = FakeBrain({"q": ProviderError("Fake didn't answer (ClientConnectorError)")})
    cases = [case(str(i), say="q") for i in range(10)]
    with pytest.raises(RunAborted) as err:
        await run(brain, "S", cases)
    assert len(brain.asked) == MAX_ERRORS_IN_A_ROW
    assert str(err.value) == ("Fake brain failed 3 cases in a row (Fake didn't answer (ClientConnectorError)); "
                              "run stopped.")
    assert "\n" not in str(err.value)


async def test_errors_not_in_a_row_dont_stop_the_run():
    brain = FakeBrain({"bad": ProviderError("down"), "ok": "Fine."})
    says = ["bad", "bad", "ok", "bad", "bad", "ok"]
    results = await run(brain, "S", [case(str(i), say=s) for i, s in enumerate(says)])
    assert len(results) == 6
