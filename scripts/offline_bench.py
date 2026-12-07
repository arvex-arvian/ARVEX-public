"""Benchmark (#41, was GitHub #181): offline speed and quality on this PC, with the internet blocked.

    python scripts/offline_bench.py                 # 10 sentences, once each
    python scripts/offline_bench.py --runs 3 --out offline-bench.md

Without `--out` it also saves the result, with the date, to `data/offline-bench.json`, which ARVEX reads out when
asked "how fast are you offline?" (`arvex/skills/offline_bench.py`).

With every connection off the PC blocked (`arvex.offline_check.no_internet`), for each test sentence it times:

- **voice:** Kokoro speaking it (seconds, and the real-time factor: speaking time / audio length; under 1 keeps up),
- **hearing:** Whisper turning that audio back into words (seconds, real-time factor) and the word error rate,
- **brain:** the local backup brain's first reply (seconds), when one is set up on this PC.

So "how fast is ARVEX offline on Dilshan's PC" is a table, not a guess, and a slower model or setting shows up the
next time it runs. No mic or speakers; nothing is downloaded, recorded or sent; the audio stays in memory. The first
sentence includes loading the models, so the table also gives the median without it.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import statistics
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from arvex.accent_score import score  # noqa: E402
from arvex.offline_check import no_internet, wav_to_float  # noqa: E402
from arvex.skills import offline_bench_result  # noqa: E402

SENTENCES = [
    "ARVEX, what time is it",
    "Set a timer for twenty five minutes",
    "Add milk and eggs to the shopping list",
    "Turn the volume down a bit",
    "Remind me to call the bank at five",
    "What's the weather like in Melbourne today",
    "Open Visual Studio Code",
    "How long is left on the timer",
    "Tell me a joke about computers",
    "Good night, go to sleep",
]
RATE = 16000
RESULT_FILE = offline_bench_result.RESULT_FILE
STEP_TIMEOUT = 120.0  # seconds one voice, hearing or brain step may take before the bench gives up on it


def _median(values: list[float]) -> float:
    return statistics.median(values) if values else 0.0


async def bench(speak, transcribe, backup=None, sentences=SENTENCES, runs: int = 1,
                timeout: float = STEP_TIMEOUT) -> dict[str, list]:
    """Rows of timings per part: {"voice": [(seconds, rtf)], "hearing": [(seconds, rtf)], "errors": [(e, words)],
    "brain": [seconds], "brain_error": [reason]}. `speak(text) -> wav bytes`, `transcribe(float32 audio) -> text`.
    A voice or hearing step slower than `timeout` seconds raises TimeoutError; a brain that fails is dropped for the
    rest of the run and the reason kept, so the voice and hearing rows still come out."""
    rows: dict[str, list] = {"voice": [], "hearing": [], "errors": [], "brain": [], "brain_error": []}
    with no_internet():
        for _ in range(runs):
            for text in sentences:
                started = time.perf_counter()
                audio = wav_to_float(await asyncio.wait_for(speak(text), timeout))
                spoke = time.perf_counter() - started
                length = max(audio.size / RATE, 0.01)
                rows["voice"].append((spoke, spoke / length))
                started = time.perf_counter()
                heard = await asyncio.wait_for(transcribe(audio), timeout)
                took = time.perf_counter() - started
                rows["hearing"].append((took, took / length))
                rows["errors"].append(score(text, heard))
                if backup is not None and getattr(backup, "kind", "") == "local" and not rows["brain_error"]:
                    started = time.perf_counter()
                    try:
                        await asyncio.wait_for(backup.complete("Answer in one short sentence.",
                                                               [{"role": "user", "content": text}], max_tokens=60),
                                               timeout)
                    except Exception as exc:  # noqa: BLE001 - any failure: keep the other rows, say why
                        rows["brain_error"].append(str(exc) or type(exc).__name__)
                    else:
                        rows["brain"].append(time.perf_counter() - started)
    return rows


def _words_right(rows: dict[str, list]) -> tuple[int, int, float]:
    """(words heard right, words said, percent right)."""
    words = sum(w for _, w in rows["errors"])
    errors = min(sum(e for e, _ in rows["errors"]), words)  # extra heard words must not give negative "right"
    return words - errors, words, 100 * (words - errors) / words if words else 0.0


def _warm(seconds: list[float]) -> float:
    return _median(seconds[1:] or seconds)  # the first one includes loading the models


def summary(rows: dict[str, list], table: str, measured: date) -> offline_bench_result.Result:
    """What ARVEX reads out later: the warm medians, the word accuracy and the date."""
    return offline_bench_result.Result(
        measured=measured, voice=round(_warm([p[0] for p in rows["voice"]]), 3),
        hearing=round(_warm([p[0] for p in rows["hearing"]]), 3),
        brain=round(_warm(rows["brain"]), 3) if rows["brain"] else None,
        accuracy=round(_words_right(rows)[2], 3), table=table)  # 3 places: says the same % as the table


def report(rows: dict[str, list]) -> str:
    def part(name: str, pairs: list[tuple[float, float]]) -> str:
        seconds, rtf = [p[0] for p in pairs], [p[1] for p in pairs]
        return (f"| {name} | {_median(seconds):.2f} | {_warm(seconds):.2f} | {max(seconds, default=0):.2f} | "
                f"{_median(rtf):.2f} |")

    right, words, accuracy = _words_right(rows)
    lines = ["| Part | Median s | Median s, models loaded | Slowest s | Real-time factor |",
             "| --- | --- | --- | --- | --- |",
             part("Voice (Kokoro)", rows["voice"]), part("Hearing (Whisper)", rows["hearing"])]
    if rows["brain"]:
        brain = rows["brain"]
        lines.append(f"| Brain (local) | {_median(brain):.2f} | {_warm(brain):.2f} | {max(brain):.2f} | - |")
    else:
        lines.append("| Brain (local) | - | - | - | - |")
    lines.append(f"\nHearing got {right} of {words} words right ({accuracy:.0f}%), from ARVEX's own voice."
                 + _brain_note(rows))
    return "\n".join(lines)


def _brain_note(rows: dict[str, list]) -> str:
    answered = len(rows["brain"])
    if rows["brain_error"]:
        reason = rows["brain_error"][0]
        if answered:
            plural = "" if answered == 1 else "s"
            return f" The local brain stopped answering after {answered} sentence{plural}: {reason}."
        return f" The local brain didn't answer: {reason}."
    return "" if answered else " No local brain on this PC, so the brain row is empty."


async def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline speed and quality on this PC (#41).")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    from arvex.offline_check import _real_parts

    speak, transcribe, _, backup = await _real_parts()
    try:
        rows = await bench(speak, transcribe, backup, runs=max(1, args.runs))
    except asyncio.TimeoutError:  # the builtin TimeoutError only from 3.11
        # Kokoro and Whisper decode in worker threads that a timeout can't stop, and asyncio.run would wait for them
        # with no limit before showing anything, so say what happened and leave now.
        print(f"A voice or hearing step took over {STEP_TIMEOUT:.0f} s, so the bench stopped.", file=sys.stderr,
              flush=True)
        sys.stdout.flush()
        os._exit(1)
    text = report(rows)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
        return 0
    try:
        offline_bench_result.save(summary(rows, text, date.today()), RESULT_FILE)
    except OSError as exc:
        print(f"Couldn't save the result for ARVEX to read out: {exc}", file=sys.stderr)
        return 1
    print(f"\nSaved for \"how fast are you offline?\": {RESULT_FILE}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
