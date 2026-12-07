"""Offline speed and quality bench (#41): fakes for the voice, hearing and brain; the internet stays blocked."""

import asyncio
import socket
from datetime import date

import pytest

from arvex import offline_check
from arvex.skills import offline_bench_result
from scripts import offline_bench
from scripts.offline_bench import bench, report, summary

from .test_offline_check import wav


async def speak(text):
    return wav(seconds=1.0, rate=16000)


async def transcribe(audio):
    return "arvex what time is it"


class Brain:
    kind = "local"

    def __init__(self):
        self.asked = []

    async def complete(self, system, messages, max_tokens=60):
        self.asked.append(messages[-1]["content"])
        return "It's half past ten."


async def test_every_sentence_is_timed_and_scored():
    brain = Brain()
    rows = await bench(speak, transcribe, brain, sentences=["ARVEX, what time is it", "Turn the volume down"], runs=2)
    assert len(rows["voice"]) == len(rows["hearing"]) == len(rows["errors"]) == len(rows["brain"]) == 4
    assert all(rtf >= 0 for _, rtf in rows["voice"]) and rows["errors"][0] == (0, 5)
    assert brain.asked == ["ARVEX, what time is it", "Turn the volume down"] * 2
    text = report(rows)
    assert text.splitlines()[0].startswith("| Part | Median s") and "| Brain (local) | " in text
    assert "Hearing got" in text and "words right" in text


async def test_no_local_brain_leaves_its_row_empty_and_the_net_stays_blocked():
    async def sneaky(audio):
        socket.create_connection(("1.1.1.1", 443), timeout=1)  # a part that reaches out fails the bench
        return ""

    rows = await bench(speak, transcribe, None, sentences=["Hello there"])
    assert rows["brain"] == [] and "No local brain on this PC" in report(rows)
    try:
        await bench(speak, sneaky, None, sentences=["x"])
    except OSError as exc:
        assert "blocked" in str(exc)
    else:
        raise AssertionError("the internet wasn't blocked")


async def test_a_brain_that_fails_keeps_voice_and_hearing_rows():
    class Down(Brain):
        async def complete(self, system, messages, max_tokens=60):
            self.asked.append(messages[-1]["content"])
            raise RuntimeError("connection refused")

    brain = Down()
    rows = await bench(speak, transcribe, brain, sentences=["one", "two"])
    assert len(rows["voice"]) == len(rows["hearing"]) == 2 and rows["brain"] == [] and len(brain.asked) == 1
    assert "local brain didn't answer: connection refused" in report(rows)


async def test_a_hung_step_times_out():
    async def hang(audio):
        await asyncio.sleep(5)

    with pytest.raises(asyncio.TimeoutError):
        await bench(speak, hang, None, sentences=["x"], timeout=0.05)


async def test_a_brain_that_stops_partway_says_after_how_many():
    class Flaky(Brain):
        async def complete(self, system, messages, max_tokens=60):
            if self.asked:
                raise RuntimeError("model unloaded")
            return await super().complete(system, messages, max_tokens)

    rows = await bench(speak, transcribe, Flaky(), sentences=["one", "two", "three"])
    assert len(rows["brain"]) == 1
    assert "stopped answering after 1 sentence: model unloaded" in report(rows)


async def test_main_leaves_at_once_when_a_step_hangs(monkeypatch, capsys):
    # A real Kokoro or Whisper step runs in a thread a timeout can't stop, and asyncio.run would wait for it with no
    # limit, so main() must exit straight away with a reason instead of returning.
    async def parts():
        return speak, transcribe, None, None

    async def timed_out(*args, **kwargs):
        raise asyncio.TimeoutError

    class Exited(Exception):
        pass

    def fake_exit(code):
        raise Exited(code)

    monkeypatch.setattr(offline_check, "_real_parts", parts)
    monkeypatch.setattr(offline_bench, "bench", timed_out)
    monkeypatch.setattr(offline_bench.os, "_exit", fake_exit)
    with pytest.raises(Exited, match="1"):
        await offline_bench.main([])
    assert "took over 120 s, so the bench stopped" in capsys.readouterr().err


def _fake_run(monkeypatch, tmp_path, rows):
    async def parts():
        return speak, transcribe, None, None

    async def fixed(*args, **kwargs):
        return rows

    monkeypatch.setattr(offline_check, "_real_parts", parts)
    monkeypatch.setattr(offline_bench, "bench", fixed)
    monkeypatch.setattr(offline_bench, "RESULT_FILE", tmp_path / "data" / "offline-bench.json")
    return tmp_path / "data" / "offline-bench.json"


ROWS = {"voice": [(9.0, 1.0), (0.4, 0.5), (0.5, 0.5)], "hearing": [(8.0, 1.0), (0.9, 0.5), (0.9, 0.5)],
        "errors": [(1, 25), (0, 25)], "brain": [], "brain_error": []}


async def test_without_out_the_result_and_date_are_saved_for_arvex(monkeypatch, tmp_path):
    saved = _fake_run(monkeypatch, tmp_path, ROWS)
    assert await offline_bench.main([]) == 0
    result = offline_bench_result.load(saved)
    assert result.measured == date.today() and result.brain is None and result.accuracy == 98.0
    assert (result.voice, result.hearing) == (0.45, 0.9)  # warm: the first sentence (loading models) left out
    assert result.table == report(ROWS)


async def test_with_out_only_the_table_is_written(monkeypatch, tmp_path):
    saved = _fake_run(monkeypatch, tmp_path, ROWS)
    out = tmp_path / "bench.md"
    assert await offline_bench.main(["--out", str(out)]) == 0
    assert out.read_text(encoding="utf-8") == report(ROWS) + "\n" and not saved.exists()


async def test_a_save_that_fails_says_so(monkeypatch, tmp_path, capsys):
    saved = _fake_run(monkeypatch, tmp_path, ROWS)
    saved.parent.write_text("a file where the folder should be", encoding="utf-8")
    assert await offline_bench.main([]) == 1
    assert "Couldn't save the result" in capsys.readouterr().err


def test_summary_keeps_the_local_brain_warm_median_and_the_tables_percent():
    rows = {**ROWS, "brain": [5.0, 1.5, 1.7], "errors": [(91, 2000)]}  # 95.45%: the table says 95, so must ARVEX
    saved = summary(rows, "t", date(2026, 11, 28))
    assert saved.brain == 1.6 and "(95%)" in report(rows) and f"{saved.accuracy:.0f}" == "95"


def test_an_over_long_transcript_never_shows_negative_words_right():
    rows = {"voice": [(1.0, 1.0)], "hearing": [(1.0, 1.0)], "errors": [(7, 5)], "brain": [], "brain_error": []}
    assert "0 of 5 words right (0%)" in report(rows)
