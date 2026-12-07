"""Change `Closes #N` to `Part of #N` when the ticket is not fully done (handbook lesson 9, #1947).

The review desk (office-review-pr.yml, scope job) runs this before the review starts, so a part-PR
is not sent back for its closing keyword. Only the PR body text is edited. The check never blocks
the review: any error is logged and the exit code stays 0.

    python scripts/closes_check.py <pr-number>      # reads and edits the PR through gh
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path

_CLOSING = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)(:?)[ \t]+#(\d+)\b", re.IGNORECASE)
_FENCE = re.compile(r"^\s*(```|~~~)")
_UNTICKED = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s*\[ \]")
# A line that is not a checkbox but still says a manual check is open.
_MANUAL = re.compile(r"^\s*(?:[-*+>]\s*)?[*_]*manual check\b", re.IGNORECASE)
_PART = re.compile(r"\bpart\s+[A-C]\b|follow-?\s?up\b|\bDilshan\b", re.IGNORECASE)
LINE = "Changed Closes to Part of: "


def open_items(text: str) -> list[str]:
    """Lines that show unfinished work: unticked boxes and "Manual check" lines (code blocks skipped)."""
    found: list[str] = []
    in_fence = False
    for line in text.splitlines():
        if _FENCE.match(line):
            in_fence = not in_fence
        elif not in_fence and (_UNTICKED.match(line) or _MANUAL.match(line)):
            found.append(line.strip())
    return found


def _why(items: list[str], where: str) -> str:
    """Say where the open items are and which kind they are (manual check, part A/B/C, follow-up, Dilshan)."""
    kinds = []
    for item in items:
        if _MANUAL.match(item):
            kinds.append("a manual check")
        elif m := _PART.search(item):
            word = m.group(0).lower()
            kinds.append("an open item for Dilshan" if word == "dilshan" else f'"{word}" in an open item')
    detail = f" ({', '.join(dict.fromkeys(kinds))})" if kinds else ""
    return f"{where} has {len(items)} open item(s){detail}"


def fix_closing(pr_body: str, tickets: dict[int, str]) -> tuple[str, str]:
    """Return (new PR body, reason). The reason is "" when nothing changed.

    `tickets` maps a ticket number to its body; a number that is missing is judged by the PR body alone.
    Text inside code blocks is ignored when looking for closing keywords and open items.
    """
    pr_open = open_items(pr_body)
    reasons: list[str] = []
    out: list[str] = []
    in_fence = False

    def swap(m: re.Match[str]) -> str:
        number = int(m.group(2))
        own = open_items(tickets.get(number, ""))
        if own:
            reasons.append(_why(own, f"#{number}"))
        elif pr_open:
            reasons.append(_why(pr_open, f"the PR body (for #{number})"))
        else:
            return m.group(0)
        return f"Part of #{number}"

    for line in pr_body.splitlines(keepends=True):
        if _FENCE.match(line):
            in_fence = not in_fence
            out.append(line)
        else:
            out.append(line if in_fence else _CLOSING.sub(swap, line))
    if not reasons:
        return pr_body, ""
    reason = "; ".join(dict.fromkeys(reasons))
    return "".join(out).rstrip("\n") + f"\n\n{LINE}{reason}\n", reason


def _gh(*args: str) -> str:
    done = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8", timeout=60, check=True)
    return done.stdout


def run(pr: str) -> str:
    """Edit the PR body when needed; return the reason ("" when unchanged)."""
    if not pr.isdigit():
        raise ValueError("PR number must be digits")
    body = _gh("pr", "view", pr, "--json", "body", "-q", ".body")
    numbers = sorted({int(m.group(2)) for m in _CLOSING.finditer(body)})
    tickets = {n: _gh("issue", "view", str(n), "--json", "body", "-q", ".body") for n in numbers}
    new, reason = fix_closing(body, tickets)
    if reason:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "body.md"
            path.write_text(new, encoding="utf-8")
            _gh("pr", "edit", pr, "--body-file", str(path))
    return reason


def main(argv: list[str]) -> int:
    try:
        reason = run(argv[0] if argv else "")
        print(f"::notice::{LINE}{reason}" if reason else "Closes check: nothing to change.")
    except Exception as exc:  # never block the review
        print(f"::warning::Closes check skipped: {type(exc).__name__}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
