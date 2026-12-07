"""Which commit this copy of ARVEX is on, read straight from `.git` (#1968).

The phone starter runs for days and checks this once a minute, so it notices an update and restarts itself on the
new code. No `git` subprocess: started from `pythonw`, a console program can flash a window. Read-only, and any
odd state (no `.git`, a worktree, a checkout half done) is None, "can't tell", so nothing acts on a guess.
"""

from __future__ import annotations

import re
from pathlib import Path

from .config import PROJECT_ROOT

SHORT = 12  # characters of the sha that are logged, spoken about and sent to a paired phone
_SHA = re.compile(r"[0-9a-f]{40}")


def disk_version(root: Path = PROJECT_ROOT) -> str | None:
    """The first SHORT characters of HEAD's commit, or None when it can't be told."""
    git = root / ".git"
    try:
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if _SHA.fullmatch(head):  # a detached HEAD holds the sha itself
            return head[:SHORT]
        if not head.startswith("ref: "):
            return None
        ref = head[len("ref: "):].strip()
        if not ref.startswith("refs/") or ".." in ref:
            return None
        loose = git / ref
        if loose.is_file():
            sha = loose.read_text(encoding="utf-8").strip()
            return sha[:SHORT] if _SHA.fullmatch(sha) else None
        return _packed(git / "packed-refs", ref)
    except (OSError, UnicodeDecodeError):
        return None


def _packed(path: Path, ref: str) -> str | None:
    """The ref's sha from packed-refs (`<sha> <ref>` lines), where git keeps refs after a `git gc`."""
    for line in path.read_text(encoding="utf-8").splitlines():
        sha, _, name = line.partition(" ")
        if name.strip() == ref and _SHA.fullmatch(sha):
            return sha[:SHORT]
    return None
