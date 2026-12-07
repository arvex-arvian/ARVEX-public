"""`python -m arvex.evals --brain claude|ollama|lmstudio|groq|gemini|backup` (#26): grade one brain on the fixed
cases, print the table and save the results; `--compare a.json b.json` shows how two runs differ.

Exit 0 when the run finished (whatever the score), 2 when the brain or a file can't be used (one line, no
traceback). Live runs are by hand only: Claude costs a few cents a run, and CI never runs this.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from .brains import BRAINS, BrainUnavailable, make, ready
from .cases import CATEGORIES, DEFAULT_PATH, CaseError, load
from .compare import CompareError, compare, read
from .prompt import system_for
from .report import RESULTS_DIR, document, table, write
from .run import Result, RunAborted, run

UNUSABLE = 2
WHAT_IF = ("Note: live ARVEX never gives a free cloud brain tools, so its tools score is a what-if. "
           "Use --no-tools to grade it the way it answers.")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m arvex.evals", description="Grade a brain on fixed cases.")
    parser.add_argument("--brain", choices=BRAINS, help="the brain to grade")
    parser.add_argument("--model", default="", help="another model on that brain")
    parser.add_argument("--no-tools", action="store_true", help="the no-tools prompt; skips the tools cases")
    parser.add_argument("--only", choices=CATEGORIES, help="run one category")
    parser.add_argument("--cases", type=Path, default=DEFAULT_PATH, help=argparse.SUPPRESS)
    parser.add_argument("--out", type=Path, default=RESULTS_DIR, help="where results go (default data/evals)")
    parser.add_argument("--compare", nargs=2, type=Path, metavar=("A.json", "B.json"), help="compare two runs")
    args = parser.parse_args(argv)
    if not args.compare and not args.brain:
        parser.error("give --brain, or --compare A.json B.json")
    return args


def _progress(result: Result) -> None:
    mark = "ok  " if result.passed else ("ERR " if result.error else "FAIL")
    why = result.error or "; ".join(result.failed)
    print(f"  {mark} {result.id}{'  ' + why if why else ''}", flush=True)


async def evaluate(args: argparse.Namespace, provider=None) -> int:
    """One graded run. `provider` replaces the real brain in tests."""
    try:
        cases, sha = load(args.cases)
        if provider is None:
            provider = make(args.brain, args.model)
    except (CaseError, BrainUnavailable, ValueError) as exc:
        print(f"evals: {exc}", file=sys.stderr)
        return UNUSABLE
    cases = [c for c in cases if (not args.only or c.category == args.only)
             and not (args.no_tools and c.category == "tools")]
    if not cases:
        print("evals: no cases left to run with those options", file=sys.stderr)
        return UNUSABLE
    ok, line = await ready(provider)
    if not ok:
        print(f"evals: {line}", file=sys.stderr)
        return UNUSABLE
    print(f"Grading {provider.name} on {len(cases)} cases ({line})")
    try:
        results = await run(provider, system_for(args.no_tools), cases, progress=_progress)
    except RunAborted as exc:
        print(f"evals: {exc}", file=sys.stderr)
        return UNUSABLE
    finally:
        ledger = getattr(provider, "ledger", None)  # Claude's costs reach the usage ledger before the loop ends
        if ledger is not None:
            await ledger.flush()
    doc = document(results, brain=args.brain, provider=provider, cases_sha256=sha, tools=not args.no_tools)
    print()
    print(table(doc["summary"], f"{provider.name} ({provider.kind})"))
    if provider.kind == "free_cloud" and not args.no_tools:
        print(WHAT_IF)
    try:
        print(f"Saved {write(doc, args.out)}")
    except OSError as exc:
        print(f"evals: the results couldn't be saved ({type(exc).__name__})", file=sys.stderr)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.compare:
        try:
            print(compare(read(args.compare[0]), read(args.compare[1])))
        except CompareError as exc:
            print(f"evals: {exc}", file=sys.stderr)
            return UNUSABLE
        return 0
    try:
        return asyncio.run(evaluate(args))
    except KeyboardInterrupt:
        print("evals: stopped", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
