"""The offline check's review follow-ups (#2196): a Whisper fallback fails hearing, a local brain that doesn't
answer reads differently from none, and a hung step fails on its own time limit instead of hanging the check."""

import asyncio

import pytest

from arvex import offline_check
from arvex.offline_check import run_checks, verdict
from arvex.providers import ProviderError
from arvex.wake import WakeWordMatcher

from .test_offline_check import LocalBrain, hears, speak


class DownBrain(LocalBrain):
    async def complete(self, system, messages, max_tokens=40):
        raise ProviderError("the local brain isn't running")


async def test_a_whisper_fallback_fails_hearing_and_names_both_models():
    steps = await run_checks(speak, hears("Arvex what time is it"), WakeWordMatcher().match, LocalBrain(),
                             heard_with=lambda: ("base.en", "small.en"))
    assert steps[1].ok is False and "small.en" in steps[1].detail and "base.en" in steps[1].detail
    assert steps[2].ok is None and "NOT work offline" in verdict(steps)


async def test_the_pass_line_names_the_model_it_heard_with():
    steps = await run_checks(speak, hears("Arvex what time is it"), WakeWordMatcher().match, LocalBrain(),
                             heard_with=lambda: ("small.en", "small.en"))
    assert steps[1].ok and "with Whisper small.en" in steps[1].detail


async def test_a_local_brain_that_fails_reads_differently_from_none():
    steps = await run_checks(speak, hears("Arvex what time is it"), WakeWordMatcher().match, DownBrain())
    assert steps[3].ok is False and "ProviderError" in steps[3].detail
    assert "the local brain didn't answer: see the brain line" in verdict(steps)
    none = await run_checks(speak, hears("Arvex what time is it"), WakeWordMatcher().match, None)
    assert "the brain needs a local model" in verdict(none) and "didn't answer" not in verdict(none)


async def test_a_hung_step_fails_on_its_time_limit_and_the_rest_are_skipped():
    async def hangs(text):
        await asyncio.sleep(60)

    steps = await run_checks(hangs, hears("x"), WakeWordMatcher().match, LocalBrain(), timeout=0.1)
    assert steps[0].ok is False and "no answer in 0.1 s" in steps[0].detail and steps[0].seconds < 5
    assert [s.ok for s in steps[1:]] == [None, None, None]


async def test_a_hung_hearing_step_fails_on_its_time_limit_and_wake_and_brain_are_skipped():
    async def hangs(audio):
        await asyncio.sleep(60)

    steps = await run_checks(speak, hangs, WakeWordMatcher().match, LocalBrain(), timeout=0.1)
    assert steps[0].ok and steps[1].ok is False and steps[1].timed_out and steps[1].seconds < 5
    assert [s.ok for s in steps[2:]] == [None, None]


def _parts(speak_with, transcribe_with):
    async def parts(heard_with=False):
        assert heard_with  # main must ask for the model reporter
        return speak_with, transcribe_with, WakeWordMatcher().match, None, lambda: ("small.en", "small.en")

    return parts


async def test_main_leaves_at_once_after_a_timeout_so_a_hung_worker_thread_cant_keep_it_open(monkeypatch, capsys,
                                                                                             tmp_path):
    async def hangs(text):
        await asyncio.sleep(60)

    exits = []

    def fake_exit(code):
        exits.append(code)
        raise SystemExit(code)

    monkeypatch.setattr(offline_check, "_real_parts", _parts(hangs, hears("x")))
    monkeypatch.setattr(offline_check, "STEP_TIMEOUT", 0.1)
    monkeypatch.setattr(offline_check.offline_check_result, "RESULT_FILE", tmp_path / "offline-check.json")
    monkeypatch.setattr(offline_check.os, "_exit", fake_exit)
    with pytest.raises(SystemExit):
        await offline_check.main()
    assert exits == [1] and "no answer in 0.1 s" in capsys.readouterr().out


async def test_main_returns_normally_when_no_step_timed_out(monkeypatch, tmp_path):
    monkeypatch.setattr(offline_check.offline_check_result, "RESULT_FILE", tmp_path / "offline-check.json")
    monkeypatch.setattr(offline_check, "_real_parts", _parts(speak, hears("Arvex what time is it")))
    monkeypatch.setattr(offline_check.os, "_exit", lambda code: pytest.fail("left with os._exit"))
    assert await offline_check.main() == 0


async def test_the_real_parts_stay_four_for_the_bench_and_add_the_model_only_when_asked(monkeypatch):
    # scripts/offline_bench.py unpacks exactly four parts from _real_parts() (#41); a fifth would crash it.
    class Whisper:
        def __init__(self, model, retry=True):
            self.model_name, self.wanted_model, self.retry = "base.en", model, retry

        async def transcribe(self, audio):
            return ""

    class Kokoro:
        def __init__(self, model_dir):
            pass

        async def synthesize(self, text):
            return b""

    monkeypatch.setattr("arvex.stt.WhisperTranscriber", Whisper)
    monkeypatch.setattr("arvex.tts.KokoroSynthesizer", Kokoro)
    monkeypatch.setattr("arvex.providers.openai_compat.backup_from_env", lambda: None)
    assert len(await offline_check._real_parts()) == 4
    *_, heard_with = await offline_check._real_parts(heard_with=True)
    used, wanted = heard_with()
    assert used == "base.en" and wanted
