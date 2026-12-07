"""Spike (#25, was GitHub #165): compare local models on ARVEX's own jobs, on this PC.

    python scripts/local_model_bench.py qwen2.5:3b llama3.2:3b phi3.5      # models already in Ollama
    python scripts/local_model_bench.py --url http://127.0.0.1:1234/v1 --runs 3 my-model   # LM Studio
    python scripts/local_model_bench.py --out bench.md qwen2.5:3b          # also write the table to a file

Each model answers the cases in `local_model_bench_cases.py` (persona, tool calls in ARVEX's format, PASS in
local-first mode, saying plainly what it can't do) with ARVEX's real prompts, `--runs` times each. The table gives
the share of passes per kind, the median and slowest reply time, and why the failures failed, so picking the
default local brain (#168) rests on numbers from this PC, not guesses. One `Pick:` line after the table names the
model to use, or none (the rule is in `pick` and docs/design/local-models.md).

Research only: nothing in `arvex/` changes. Only a server on this PC is allowed (127.0.0.1, localhost, ::1), so no
question leaves the PC; nothing is downloaded (pull models in Ollama first) and nothing is saved unless --out.
"""

from __future__ import annotations

import argparse
import asyncio
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from urllib.parse import urlparse  # noqa: E402

from arvex.providers.openai_settings import LOCAL_HOSTS  # noqa: E402
from scripts.local_model_bench_cases import CASES, check  # noqa: E402

DEFAULT_URL = "http://127.0.0.1:11434/v1"
KINDS = ("persona", "tools", "pass", "honest")
MUST_PASS, BAR, CLOSE = ("tools", "pass"), 80, 5  # tools and pass >= 80% to qualify; within 5 points, faster wins
NO_PICK = "Pick: none, keep Claude with no local default"


def local_url(url: str) -> str | None:
    """The URL when it is http(s) on this PC, else None: no bench question may leave the PC."""
    try:
        parts = urlparse(url)
    except ValueError:
        return None
    ok = parts.scheme in ("http", "https") and (parts.hostname or "") in LOCAL_HOSTS
    return url.rstrip("/") if ok else None


async def run_model(provider, runs: int = 1, cases=CASES) -> dict:
    """{kind: [passed, total]}, every reply time, and failure reasons, for one model."""
    score: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    times, reasons = [], Counter()
    for _ in range(runs):
        for case in cases:
            started = time.perf_counter()
            try:
                reply = await provider.complete(case.system, [{"role": "user", "content": case.ask}], max_tokens=200)
                times.append(time.perf_counter() - started)  # only answers count: a quick error isn't speed (#2197)
                problems = check(case, reply)
            except Exception as exc:  # noqa: BLE001 - a model that errors is a failing row, not a crashed bench
                problems = [f"error: {type(exc).__name__}"]
            score[case.kind][1] += 1
            if problems:
                reasons[f"{case.kind}: {problems[0]}"] += 1
            else:
                score[case.kind][0] += 1
    return {"score": dict(score), "times": times, "reasons": reasons}


def percent(r: dict, kinds=KINDS) -> float:
    """Share of passes over `kinds`, 0 to 100 (0 when nothing ran)."""
    got = sum(r["score"].get(k, [0, 0])[0] for k in kinds)
    return 100 * got / max(sum(r["score"].get(k, [0, 0])[1] for k in kinds), 1)


def pick(results: dict[str, dict]) -> str:
    """The `Pick:` line. Tools and pass both >= 80% qualify; the highest "All" wins, unless another qualifier
    within 5 points has a lower median reply time, then the fastest of those wins."""
    ok = {m: r for m, r in results.items() if r["times"] and all(percent(r, (k,)) >= BAR for k in MUST_PASS)}
    if not ok:
        return NO_PICK
    best = max(percent(r) for r in ok.values())
    close = [m for m, r in ok.items() if percent(r) >= best - CLOSE]
    model = min(close, key=lambda m: (statistics.median(ok[m]["times"]), -percent(ok[m])))
    r = ok[model]
    return (f"Pick: {model} (tools {percent(r, ('tools',)):.0f}%, pass {percent(r, ('pass',)):.0f}%, "
            f"all {percent(r):.0f}%, median {statistics.median(r['times']):.1f} s)")


def table(results: dict[str, dict]) -> str:
    head = "| Model | " + " | ".join(KINDS) + " | All | Median s | Slowest s |"
    lines = [head, "|" + " --- |" * (len(KINDS) + 4)]
    for model, r in results.items():
        cells, won, total = [], 0, 0
        for kind in KINDS:
            got, out_of = r["score"].get(kind, [0, 0])
            won, total = won + got, total + out_of
            cells.append(f"{got}/{out_of}")
        times = r["times"]
        speed = f"{statistics.median(times):.1f} | {max(times):.1f}" if times else "- | -"  # no answer, no speed
        lines.append(f"| {model} | " + " | ".join(cells) + f" | {round(100 * won / max(total, 1))}% | {speed} |")
    for model, r in results.items():
        if r["reasons"]:
            common = "; ".join(f"{why} (x{n})" for why, n in r["reasons"].most_common(4))
            lines.append(f"\n{model} failed most on: {common}")
    return "\n".join(lines)


async def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare local models on ARVEX's jobs (#25).")
    parser.add_argument("models", nargs="+")
    parser.add_argument("--url", default=DEFAULT_URL, help="an OpenAI-style server on this PC")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    url = local_url(args.url)
    if url is None:
        print("The server must be on this PC (127.0.0.1, localhost or ::1), so no question leaves it.")
        return 2
    from arvex.providers.openai_compat import OpenAICompatProvider

    results = {}
    for model in args.models:
        print(f"Running {model}...", flush=True)
        results[model] = await run_model(OpenAICompatProvider(url, model), max(1, args.runs))
    if not any(r["times"] for r in results.values()):
        print(table(results))
        print("No model answered at all (every call failed): is the server running and the model pulled? "
              "This run is broken, not a result.")
        return 1
    text = table(results) + "\n\n" + pick(results)
    print(text)
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
