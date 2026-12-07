"""The score of one run (#26): a summary, the table printed after a run and the results file.

The results file goes to `data/evals/` (git-ignored). It holds the invented prompts' replies and the scores, never
a key or a header.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import statistics
from pathlib import Path

from ..config import PROJECT_ROOT
from .cases import CATEGORIES
from .run import Result

SCHEMA = 1
RESULTS_DIR = PROJECT_ROOT / "data" / "evals"


def _percent(passed: int, total: int) -> float:
    return round(100 * passed / total, 1) if total else 0.0


def percentiles(values: list[float]) -> tuple[float | None, float | None]:
    """(median, p90) of `values`, or None for each when there are none."""
    if not values:
        return None, None
    if len(values) == 1:
        return values[0], values[0]
    return statistics.median(values), statistics.quantiles(values, n=10, method="inclusive")[-1]


def summarise(results: list[Result]) -> dict:
    """Passed / total per category and overall, errors, and the median and p90 time to first token (ms) of
    the cases that answered."""
    categories = {}
    for cat in CATEGORIES:
        mine = [r for r in results if r.category == cat]
        if mine:
            passed = sum(r.passed for r in mine)
            categories[cat] = {"passed": passed, "total": len(mine), "errors": sum(bool(r.error) for r in mine),
                               "percent": _percent(passed, len(mine))}
    passed = sum(r.passed for r in results)
    p50, p90 = percentiles([r.ttft_ms for r in results if r.ttft_ms is not None])
    return {"categories": categories, "passed": passed, "total": len(results),
            "errors": sum(bool(r.error) for r in results), "percent": _percent(passed, len(results)),
            "ttft_p50_ms": None if p50 is None else round(p50), "ttft_p90_ms": None if p90 is None else round(p90)}


def _ms(value) -> str:
    return "-" if value is None else f"{value:.0f} ms"


def table(summary: dict, title: str) -> str:
    """The per-category table, the overall score and the first-token times, as printed after a run."""
    lines = [title, f"{'category':<10} {'passed':>6} {'total':>6} {'%':>6}  errors"]
    for cat, row in summary["categories"].items():
        lines.append(f"{cat:<10} {row['passed']:>6} {row['total']:>6} {row['percent']:>5.0f}%  {row['errors']}")
    lines.append(f"{'overall':<10} {summary['passed']:>6} {summary['total']:>6} {summary['percent']:>5.0f}%  "
                 f"{summary['errors']}")
    lines.append(f"first token: median {_ms(summary['ttft_p50_ms'])}, p90 {_ms(summary['ttft_p90_ms'])}")
    return "\n".join(lines)


def document(results: list[Result], *, brain: str, provider, cases_sha256: str, tools: bool) -> dict:
    """The results file's content. Only names, scores and replies: the provider's key is never read here."""
    return {"schema": SCHEMA, "brain": brain, "name": provider.name, "kind": provider.kind,
            "model": getattr(provider, "model", ""), "cases_sha256": cases_sha256, "tools": tools,
            "when": dt.datetime.now().isoformat(timespec="seconds"),
            "cases": [dataclasses.asdict(r) for r in results], "summary": summarise(results)}


def write(doc: dict, folder: Path = RESULTS_DIR, now: dt.datetime | None = None) -> Path:
    """Save `doc` as `<brain>-<yyyymmdd-hhmmss>.json` in `folder` and return the path."""
    folder.mkdir(parents=True, exist_ok=True)
    stamp = (now or dt.datetime.now()).strftime("%Y%m%d-%H%M%S")
    path = folder / f"{doc['brain']}-{stamp}.json"
    path.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
    return path
