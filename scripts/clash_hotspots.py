"""Weekly clash-hotspot report (#1641): the files that make open PRs clash, before they clash again.

The PR clashes of October and November came from a few big files every ticket edited (#1627 to #1635). This lists:

- files touched by PR_LIMIT (3) or more open PRs,
- files changed CHANGE_LIMIT (20) or more times on main in the last DAYS (14) days,
- code files (`.py`, `.js`, `.html`, `.css` under arvex/, scripts/, web/, dashboard/) at NEAR_LIMIT (170) lines or
  more: an early warning before the 200-line limit in tests/test_file_size_limit.py.

The Delivery Lead runs it on Mondays with the open PRs' files (lead_guards.clash_week) and logs report_lines().
It only reports: no tickets, no pushes. Plain script, no AI.

    python scripts/clash_hotspots.py   # the main-branch half (no open PRs), from this clone's origin/main
"""

from __future__ import annotations

import subprocess
from collections import Counter
from collections.abc import Callable, Iterable

CODE_DIRS = ("arvex/", "scripts/", "web/", "dashboard/")
CODE_EXTS = (".py", ".js", ".html", ".css")
PR_LIMIT = 3
CHANGE_LIMIT = 20
NEAR_LIMIT = 170
DAYS = 14
TOP = 5
GIT_TIMEOUT = 60
# Shared files that made PRs clash before (#1627 to #1635, #1934). The office manager holds a ticket that names
# one of these, by path or by its file name alone when no other entry shares it, while an open PR changes it.
HOTSPOTS = (
    "arvex/assistant.py",
    "arvex/main.py",
    "scripts/office_manager.py",
    "dashboard/hq/hq.js",
    "dilshans-requests/README.md",
    "README.md",
    "CHANGELOG.md",
    ".env.example",
    "docs/CONFIGURATION.md",
    "docs/VOICE_COMMANDS.md",
    "docs/office-runbook.md",
)


def is_code(path: str) -> bool:
    return path.startswith(CODE_DIRS) and path.endswith(CODE_EXTS)


def pr_counts(pr_files: dict[int, Iterable[str]]) -> Counter:
    """How many open PRs touch each file. A PR listing a file twice counts once."""
    return Counter(f for files in pr_files.values() for f in set(files))


def change_counts(log_text: str) -> Counter:
    """How many commits changed each file, from `git log --name-only --format=` (one path a line, blank between)."""
    return Counter(line.strip() for line in log_text.splitlines() if line.strip())


def line_counts(grep_text: str) -> dict[str, int]:
    """Lines per file from `git grep -c "" <ref> -- <dirs>`: "<ref>:<path>:<count>" a line."""
    out = {}
    for line in grep_text.splitlines():
        head, _, count = line.rpartition(":")
        if not head or not count.isdigit():
            continue
        path = head.split(":", 1)[1] if ":" in head else head  # without the "origin/main:" prefix
        out[path] = int(count)
    return out


def find(pr_files: dict[int, Iterable[str]], log_text: str, grep_text: str) -> dict:
    """{"hotspots": [(path, open PRs, changes)], "near_limit": [(path, lines)]}, the worst first."""
    prs, changes = pr_counts(pr_files), change_counts(log_text)
    hot = [(f, prs[f], changes[f]) for f in set(prs) | set(changes)
           if prs[f] >= PR_LIMIT or changes[f] >= CHANGE_LIMIT]
    hot.sort(key=lambda h: (-h[1], -h[2], h[0]))
    near = [(f, n) for f, n in line_counts(grep_text).items() if is_code(f) and n >= NEAR_LIMIT]
    near.sort(key=lambda x: (-x[1], x[0]))
    return {"hotspots": hot, "near_limit": near}


def report_lines(found: dict, top: int = TOP) -> list[str]:
    """The two lines for the Delivery Lead's log and state. Paths and counts only."""
    hot = found["hotspots"][:top]
    near = found["near_limit"]
    return [
        "Top clash files this week: "
        + (", ".join(f"{f} ({p} open PRs, {c} changes in {DAYS} days)" for f, p, c in hot) or "none"),
        f"Code files at {NEAR_LIMIT}+ lines: " + (", ".join(f"{f} ({n})" for f, n in near) or "none")
        + (f"; split first: {', '.join(f for f, _ in near[:3])}" if near else ""),
    ]


def read(git: Callable[..., tuple[int, str]], pr_files: dict[int, Iterable[str]], ref: str = "origin/main") -> dict:
    """The thin reader: main's history and line counts through `git(*args) -> (returncode, output)`.
    Raises RuntimeError when git fails, so the caller logs it and tries again next week."""
    rc, log_text = git("log", ref, f"--since={DAYS}.days.ago", "--no-merges", "--name-only", "--format=")
    if rc:
        raise RuntimeError(f"git log failed: {log_text[-200:]}")
    rc, grep_text = git("grep", "-c", "", ref, "--", *(d.rstrip("/") for d in CODE_DIRS))
    if rc not in (0, 1):  # 1: no match at all
        raise RuntimeError(f"git grep failed: {grep_text[-200:]}")
    return find(pr_files, log_text, grep_text)


def _git(*args: str) -> tuple[int, str]:
    r = subprocess.run(["git", *args], capture_output=True, text=True, timeout=GIT_TIMEOUT)
    return r.returncode, r.stdout if r.returncode in (0, 1) else r.stderr


if __name__ == "__main__":
    for line in report_lines(read(_git, {})):
        print(line)
