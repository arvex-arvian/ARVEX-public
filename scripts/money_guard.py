"""Fail a branch that adds something paid without Dilshan's yes (#2303, handbook lesson 41).

Dilshan pays only for his Claude and Gemini subscriptions. This reads the lines the branch adds against
`origin/main` (commits, uncommitted edits and new untracked files) and flags the paid signals listed in
`config.d/240-money-guard.md`: billing or plan steps, card or payment fields, and paid services, SDKs or keys.
A flagged line passes only when the same branch adds a row naming it to `docs/money-approvals.md`, with the
amount and when Dilshan said yes. Plain script, no AI, no network: git only.

    python scripts/money_guard.py                 # exit 0 clean, 1 flagged (file:line listed), 2 git failed
    python scripts/money_guard.py --base origin/main
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORDS = "config.d/240-money-guard.md"
APPROVALS = "docs/money-approvals.md"
# The word list, the approvals, the built copies of config.d and the guard's own code and tests name the words.
SKIP = {WORDS, APPROVALS, "docs/CONFIGURATION.md", ".env.example",
        "scripts/money_guard.py", "tests/test_money_guard.py"}
PACKAGE_FILES = re.compile(r"(^|/)(requirements[^/]*|pyproject\.toml)$")
_HUNK = re.compile(r"^@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_TICKS = re.compile(r"`([^`]+)`")


class GuardError(Exception):
    pass


@dataclass(frozen=True)
class Words:
    paid: tuple[str, ...]  # flagged in any file
    packages: tuple[str, ...]  # flagged only in requirements files and pyproject.toml
    rule_text: tuple[str, ...]  # a Markdown line holding one of these states the rule and is never flagged
    not_a_cost: tuple[str, ...] = ()  # a marked line names a paid word but costs nothing; never in package files


def load_words(path: Path | None = None) -> Words:
    """The words from the table in the config.d fragment. A fragment with no paid words is an error, not a pass."""
    path = path or ROOT / WORDS
    paid: list[str] = []
    packages: list[str] = []
    rule_text: list[str] = []
    not_a_cost: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if not line.startswith("|") or len(cells) < 2:
            continue
        kind, words = cells[0].lower(), [w.lower() for w in _TICKS.findall(cells[1])]
        if kind.startswith("rule text"):
            rule_text += words
        elif kind.startswith("not a cost"):
            not_a_cost += words
        elif kind.startswith("paid package"):
            packages += words
        else:
            paid += words
    if not paid:
        raise GuardError(f"{path.name}: no paid words found in its table")
    return Words(tuple(paid), tuple(packages), tuple(rule_text), tuple(not_a_cost))


def _has(text: str, word: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(word)}(?![a-z0-9])", text) is not None


def added_lines(diff: str) -> list[tuple[str, int, str]]:
    """(path, line number in the new file, text) for every line a unified diff adds."""
    found: list[tuple[str, int, str]] = []
    path, old_left, new_left, number = "", 0, 0, 0
    for line in diff.splitlines():
        if old_left or new_left:  # inside a hunk: count lines, so an added "+++ x" line is never a header
            if line.startswith("+"):
                if path:
                    found.append((path, number, line[1:]))
                number, new_left = number + 1, new_left - 1
            elif line.startswith("-"):
                old_left -= 1
            elif not line.startswith("\\"):
                number, old_left, new_left = number + 1, old_left - 1, new_left - 1
        elif line.startswith("+++ "):
            name = line[4:]
            path = name[2:] if name.startswith("b/") else ""  # "+++ /dev/null": a deleted file adds nothing
        elif m := _HUNK.match(line):
            old_left = int(m.group(1) if m.group(1) is not None else 1)
            new_left = int(m.group(3) if m.group(3) is not None else 1)
            number = int(m.group(2))
    return found


def approved_items(added: list[tuple[str, int, str]]) -> list[str]:
    """The Item cells of complete rows this branch adds to docs/money-approvals.md (amount and date have a digit)."""
    items: list[str] = []
    for path, _, text in added:
        cells = [c.strip() for c in text.strip().strip("|").split("|")]
        if path != APPROVALS or not text.lstrip().startswith("|") or len(cells) < 3:
            continue
        item, amount, when = cells[:3]
        if item and not set(item) <= set("-: ") and re.search(r"\d", amount) and re.search(r"\d", when):
            items.append(item.lower())
    return items


def findings(added: list[tuple[str, int, str]], words: Words) -> list[str]:
    """`file:line: "word"` for each added line with a paid word and no approval row naming that word."""
    approved = approved_items(added)
    out: list[str] = []
    for path, number, text in added:
        low, package_file = text.lower(), bool(PACKAGE_FILES.search(path))
        if path in SKIP or (path.endswith(".md") and any(marker in low for marker in words.rule_text)):
            continue
        if not package_file and any(marker in low for marker in words.not_a_cost):
            continue
        pool = words.paid + (words.packages if package_file else ())
        hits = [w for w in dict.fromkeys(pool) if _has(low, w) and not any(_has(item, w) for item in approved)]
        if hits:
            out.append(f"{path}:{number}: {', '.join(repr(w) for w in hits)}")
    return out


def _git(root: Path, *args: str) -> str:
    try:
        done = subprocess.run(["git", "-c", "core.quotePath=false", *args], cwd=root, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise GuardError(f"git {args[0]} failed: {exc}") from exc
    if done.returncode != 0:
        raise GuardError(f"git {' '.join(args)} failed: {done.stderr.strip()}")
    return done.stdout


def branch_added_lines(root: Path, base: str, untracked: bool = True) -> list[tuple[str, int, str]]:
    """Every line the working tree adds since it left `base`, untracked new files included unless told not to."""
    fork = _git(root, "merge-base", base, "HEAD").strip()
    added = added_lines(_git(root, "diff", "--no-color", "--no-ext-diff", "--unified=0", fork))
    names = _git(root, "ls-files", "--others", "--exclude-standard", "-z").split("\0") if untracked else []
    for name in names:
        try:
            text = (root / name).read_text(encoding="utf-8") if name else ""
        except (OSError, UnicodeDecodeError):
            continue  # a binary or unreadable new file has no text lines to check
        added += [(name, n, line) for n, line in enumerate(text.splitlines(), 1)]
    return added


def check(root: Path | None = None, base: str = "origin/main", untracked: bool = True) -> list[str]:
    root = root or ROOT
    return findings(branch_added_lines(root, base, untracked), load_words(root / WORDS))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", default="origin/main", help="the branch to compare with (default origin/main)")
    args = parser.parse_args(argv)
    try:
        found = check(base=args.base)
    except GuardError as exc:
        print(f"money guard: could not read the branch: {exc}", file=sys.stderr)
        return 2
    if not found:
        print("money guard: nothing paid added")
        return 0
    print("money guard: this branch adds something that may cost money, with no approval row for it:")
    print("\n".join(f"  {line}" for line in found))
    print(f"Dilshan pays only for Claude and Gemini. Ask him first; with his yes, add a row to {APPROVALS}.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
