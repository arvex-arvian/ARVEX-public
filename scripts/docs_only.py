"""Decide whether a pull request only changes plain documents.

Docs-only PRs skip the security review and get a cheaper approver (see
.github/workflows/office-review.yml). The rule fails closed: anything unclear
counts as code. Reads one path per line on stdin (for a rename, both the new
and the old path) and prints "true" or "false".
"""

from __future__ import annotations

import re
import sys

# Files Claude Code loads as instructions, or that Dilshan copies commands from.
_INSTRUCTIONS = {"claude.md", "claude.local.md", "agents.md"}
_RISKY_NAME = re.compile(r"setup|install|config|privacy|security|testing|release|changelog|readme")


def is_plain_doc(path: str) -> bool:
    """True for a design note or similar under docs/ that nothing runs or loads."""
    parts = path.strip().lower().split("/")
    name = parts[-1]
    if parts[0] != "docs" or len(parts) < 2 or not name.endswith(".md"):
        return False
    if any(p in ("", "..") or p.startswith(".") for p in parts):
        return False
    return name not in _INSTRUCTIONS and not _RISKY_NAME.search("/".join(parts))


def docs_only(paths: list[str]) -> bool:
    paths = [p for p in (p.strip() for p in paths) if p]
    return bool(paths) and all(is_plain_doc(p) for p in paths)


def main() -> None:
    try:
        result = docs_only(sys.stdin.read().splitlines())
    except Exception:  # noqa: BLE001 - fail closed on anything odd
        result = False
    print("true" if result else "false")


if __name__ == "__main__":
    main()
