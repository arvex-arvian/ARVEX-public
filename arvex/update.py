"""Keep the copy of ARVEX on Dilshan's PC up to date, safely (#1304).

The copy in C:\\Users\\dilsh\\ARVEX lagged the office by 47 commits: nothing updated it, and a plain `git pull`
stops while one of his own untracked folders sits where `main` now has tracked files. This module
reads how far behind the copy is, decides whether an update is safe, and applies it. Only stdlib, because the
out-of-process step (arvex/updater.py) runs it while ARVEX itself is closed.

The rules, all of them about never losing his work:
- Fast-forward to origin/main only. Never reset, clean, stash or force a checkout.
- Refuse, and change nothing, when the copy is not on `main`, has its own commits, has edited tracked files, or
  has an untracked or ignored path that `main` now has too (git would stop partway; we look first).
- Dependencies are reinstalled only when requirements.lock changed. If that fails git has not moved yet, the
  old lock is put back, and ARVEX starts on the old commit.
- Every git call is an argument list with a timeout and GIT_TERMINAL_PROMPT=0. Raw git output is never
  logged or spoken (stderr can hold the remote URL): only the fixed codes below.

The types and spoken words live in `update_types.py`, the record and the idle gate in `update_record.py` (#1731),
and every name is imported back here. The git calls stay here: tests patch them on this module.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from .update_record import (  # noqa: F401
    IDLE_SECONDS,
    STATUS_FILE,
    IdleGate,
    already_failed,
    is_idle,
    last_attempt,
    log,
    read_record,
    status_path,
    venv_python,
    write_record,
)
from .update_types import _SAFE_NAME, _SPOKEN, Refusal, UpdateResult, UpdateStatus, blocking_names  # noqa: F401

BRANCH = "main"
REMOTE_REF = "origin/main"
GIT_TIMEOUT = 20.0
PIP_TIMEOUT = 300.0


def _env() -> dict[str, str]:
    env = dict(os.environ)
    env.update(GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0",
               GCM_INTERACTIVE="never")  # else Git Credential Manager opens a sign-in box over ARVEX
    return env


def _git(repo: Path, *args: str, timeout: float = GIT_TIMEOUT) -> subprocess.CompletedProcess[str] | None:
    """Run git in `repo`. None when it couldn't run or timed out. Its output stays with the caller."""
    try:
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=timeout,
                              env=_env(), check=False, stdin=subprocess.DEVNULL,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None


def _out(repo: Path, *args: str, timeout: float = GIT_TIMEOUT) -> str | None:
    done = _git(repo, *args, timeout=timeout)
    return done.stdout.strip() if done is not None and done.returncode == 0 else None


def head_sha(repo: Path) -> str | None:
    """The full sha of `repo`'s HEAD, or None if git can't say."""
    return _out(repo, "rev-parse", "HEAD")


def fetch(repo: Path, timeout: float = GIT_TIMEOUT) -> bool:
    done = _git(repo, "fetch", "--quiet", "origin", BRANCH, timeout=timeout)
    return done is not None and done.returncode == 0


def status(repo: Path, *, fetch_first: bool, timeout: float = GIT_TIMEOUT,
           now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> UpdateStatus:
    """How far behind `repo` is. Never raises; whatever can't be read is None."""
    fetched = fetch(repo, timeout) if fetch_first else False
    head = _out(repo, "rev-parse", "--short=12", "HEAD")
    target = _out(repo, "rev-parse", "--short=12", REMOTE_REF)
    count = _out(repo, "rev-list", "--count", f"HEAD..{REMOTE_REF}")
    behind = int(count) if count is not None and count.isdigit() and head and target else None
    oldest = None
    if behind:
        # Unix seconds, not %cI: newer git prints a trailing Z there, which Python 3.10 can't parse.
        dates = (_out(repo, "log", "--format=%ct", f"HEAD..{REMOTE_REF}") or "").split()
        try:
            oldest = datetime.fromtimestamp(int(dates[-1]), timezone.utc) if dates else None
        except (ValueError, OverflowError, OSError):
            oldest = None
    return UpdateStatus(head, target, behind, oldest, now(), fetched)


def in_the_way(repo: Path, target: str = REMOTE_REF) -> list[str] | None:
    """Top-level names of paths that `target` adds and that already exist in the working tree untracked or
    ignored (so they are not in HEAD, and git would refuse to overwrite them). None if git couldn't say."""
    done = _git(repo, "diff", "--name-only", "-z", "--no-renames", "--diff-filter=A", "HEAD", target)
    if done is None or done.returncode != 0:
        return None
    found: list[str] = []
    for path in filter(None, done.stdout.split("\0")):
        parts = path.split("/")
        for i in range(1, len(parts) + 1):
            here = repo.joinpath(*parts[:i])
            # The path itself, or a parent of it that is a file where a folder has to go.
            if os.path.lexists(here) and (i == len(parts) or not here.is_dir()):
                if parts[0] not in found:
                    found.append(parts[0])
                break
    return found


def precheck(repo: Path, target: str = REMOTE_REF) -> Refusal | None:
    """None when a fast-forward to `target` is safe, else the one reason it isn't. Changes nothing."""
    branch = _out(repo, "symbolic-ref", "--short", "-q", "HEAD")
    if branch is None:
        return Refusal.NOT_ON_MAIN if _out(repo, "rev-parse", "--git-dir") is not None else Refusal.GIT_FAILED
    if branch != BRANCH:
        return Refusal.NOT_ON_MAIN
    dirty = _out(repo, "status", "--porcelain", "--untracked-files=no")
    if dirty is None:
        return Refusal.GIT_FAILED
    if dirty:
        return Refusal.TRACKED_EDITS
    ahead = _out(repo, "rev-list", "--count", f"{target}..HEAD")
    if ahead is None or not ahead.isdigit():
        return Refusal.GIT_FAILED
    if int(ahead) > 0:
        return Refusal.LOCAL_COMMITS
    ancestor = _git(repo, "merge-base", "--is-ancestor", "HEAD", target)
    if ancestor is None or ancestor.returncode not in (0, 1):
        return Refusal.GIT_FAILED
    if ancestor.returncode == 1:
        return Refusal.LOCAL_COMMITS
    blocked = in_the_way(repo, target)
    if blocked is None:
        return Refusal.GIT_FAILED
    return Refusal.UNTRACKED_IN_THE_WAY if blocked else None


def _lock_differs(repo: Path, target: str) -> bool | None:
    done = _git(repo, "diff", "--quiet", "HEAD", target, "--", "requirements.lock")
    if done is None or done.returncode not in (0, 1):
        return None
    return done.returncode == 1


def _install_lock(repo: Path, ref: str, python: Path, timeout: float = PIP_TIMEOUT) -> bool:
    """pip install --require-hashes of requirements.lock as it is at `ref`. The file goes to a temporary place."""
    shown = _git(repo, "show", f"{ref}:requirements.lock")
    if shown is None or shown.returncode != 0:
        return False
    with tempfile.TemporaryDirectory(prefix="arvex-lock-") as tmp:
        lock = Path(tmp) / "requirements.lock"
        lock.write_text(shown.stdout, encoding="utf-8")
        try:
            done = subprocess.run([str(python), "-m", "pip", "install", "--require-hashes", "-r", str(lock)],
                                  cwd=repo, capture_output=True, text=True, timeout=timeout, check=False,
                                  stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            return False
        return done.returncode == 0


def apply(repo: Path, python: Path, target: str = REMOTE_REF) -> UpdateResult:
    """Fast-forward `repo` to `target`. Only called while ARVEX is closed (arvex/updater.py).

    Never raises. Nothing moves unless every check passes; a failed dependency install puts the old
    lock back and leaves git where it was.
    """
    start = _out(repo, "rev-parse", "--short=12", "HEAD")
    goal_full = _out(repo, "rev-parse", "--verify", "-q", f"{target}^{{commit}}")
    if goal_full is None:
        return UpdateResult(f"refused:{Refusal.GIT_FAILED.value}", start, None)
    goal = goal_full[:12]
    if (why := precheck(repo, goal_full)) is not None:
        return UpdateResult(f"refused:{why.value}", start, goal)
    if start == goal:
        return UpdateResult("updated", start, goal)
    changed = _lock_differs(repo, goal_full)
    if changed is None:
        return UpdateResult(f"refused:{Refusal.GIT_FAILED.value}", start, goal)
    if changed and not _install_lock(repo, goal_full, python):
        _install_lock(repo, "HEAD", python)  # put back what the old commit needs
        return UpdateResult("deps_failed", start, goal)
    merged = _git(repo, "merge", "--ff-only", "--quiet", goal_full)
    if merged is None or merged.returncode != 0:
        if changed:
            _install_lock(repo, "HEAD", python)
        return UpdateResult("merge_failed", start, goal)
    return UpdateResult("updated", start, goal)

