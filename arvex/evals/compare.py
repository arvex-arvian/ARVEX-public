"""`--compare a.json b.json` (#26): how the score moved between two results files, and which cases flipped."""

from __future__ import annotations

import json
from pathlib import Path

from .report import SCHEMA


class CompareError(ValueError):
    """A results file can't be read. The message is one line."""


def read(path: Path) -> dict:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CompareError(f"can't read {path.name} ({type(exc).__name__})") from None
    if not (isinstance(doc, dict) and doc.get("schema") == SCHEMA and _summary_ok(doc.get("summary"))
            and isinstance(doc.get("cases"), list)
            and all(isinstance(c, dict) and "id" in c and "passed" in c for c in doc["cases"])):
        raise CompareError(f"{path.name} is not an evals results file")
    return doc


def _summary_ok(summary) -> bool:
    if not isinstance(summary, dict) or not isinstance(summary.get("percent"), (int, float)):
        return False
    cats = summary.get("categories", {})
    return isinstance(cats, dict) and all(isinstance(r, dict) and isinstance(r.get("percent"), (int, float))
                                          for r in cats.values())


def _label(doc: dict) -> str:
    return f"{doc.get('name') or doc.get('brain')} ({doc.get('when', '?')})"


def _row(name: str, a: dict | None, b: dict | None) -> str:
    pa = None if a is None else a["percent"]
    pb = None if b is None else b["percent"]
    left = "-" if pa is None else f"{pa:.0f}%"
    right = "-" if pb is None else f"{pb:.0f}%"
    delta = "" if pa is None or pb is None else f"{pb - pa:+.0f}"
    return f"{name:<10} {left:>6} {right:>6} {delta:>6}"


def compare(a: dict, b: dict) -> str:
    """The change per category and overall (b minus a, in points), the first-token change and the flipped cases."""
    lines = [f"A: {_label(a)}", f"B: {_label(b)}"]
    if a.get("cases_sha256") != b.get("cases_sha256"):
        lines.append("Warning: the two runs used different cases, so the scores don't compare exactly.")
    lines.append(f"{'category':<10} {'A':>6} {'B':>6} {'change':>6}")
    cats_a, cats_b = a["summary"].get("categories", {}), b["summary"].get("categories", {})
    for cat in dict.fromkeys([*cats_a, *cats_b]):
        lines.append(_row(cat, cats_a.get(cat), cats_b.get(cat)))
    lines.append(_row("overall", a["summary"], b["summary"]))
    for key, label in (("ttft_p50_ms", "median"), ("ttft_p90_ms", "p90")):
        va, vb = a["summary"].get(key), b["summary"].get(key)
        if isinstance(va, (int, float)) and isinstance(vb, (int, float)):
            lines.append(f"first token {label}: {va} ms -> {vb} ms ({vb - va:+} ms)")
    passed_a = {c["id"]: c["passed"] for c in a.get("cases", [])}
    flipped = [(c["id"], c["passed"]) for c in b.get("cases", [])
               if c["id"] in passed_a and passed_a[c["id"]] != c["passed"]]
    for cid, now_passes in flipped:
        lines.append(f"  {cid}: {'now passes' if now_passes else 'now fails'}")
    if not flipped:
        lines.append("No case changed between pass and fail.")
    return "\n".join(lines)
