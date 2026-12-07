"""The niche-scan thread's daily scratch checkout as one fixed command (#1342), so one exact allow rule covers it.

Run from the main checkout as `python scripts/scratch_checkout.py`, with no arguments. In a fixed order it:
1. creates or resets the git worktree `.scratch/niche-scan` on the local branch `scratch/niche-scan` at `origin/main`
   (local refs only, no fetch),
2. copies the notes from `.scratch/niche-scan-inbox/` into `dilshans-requests/earning/niche-scans/` there,
3. commits them in the worktree (a local commit; this script never pushes),
4. runs `python -m pytest -q` in the worktree,
5. moves the copied notes into `.scratch/niche-scan-inbox/done/`, only once steps 1 to 4 all worked.

Exit 0: done, or no notes to do. Exit 1: a step failed or timed out (the message names it; the inbox is left as it
was). Exit 2: an argument was given, a scratch folder is missing, or a path resolves outside `<repo>/.scratch`.
Every step is one argument-list call with a timeout and no shell, and logs one line. Standard library only.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
INBOX = "niche-scan-inbox"
WORKTREE = "niche-scan"
BRANCH = "scratch/niche-scan"
BASE = "origin/main"
NOTES_DIR = Path("dilshans-requests", "earning", "niche-scans")
NOTE_NAME = re.compile(r"\d{4}-\d{2}-\d{2}-\d{4}\.md")
GIT_TIMEOUT = 60  # seconds, as for every office git call (handbook lesson 23)
PYTEST_TIMEOUT = 600

Runner = Callable[..., subprocess.CompletedProcess]


class ScratchRefused(Exception):
    """A scratch path is missing or resolves outside `<repo>/.scratch`: exit 2."""


class StepFailed(Exception):
    """A step failed or timed out: exit 1."""


def log(line: str) -> None:
    print(f"scratch_checkout: {line}", flush=True)


def resolve_scratch(repo: Path, name: str, must_exist: bool = True) -> Path:
    """`<repo>/.scratch/<name>`, resolved, or ScratchRefused if missing or (through a link or junction) outside."""
    area = (repo / ".scratch").resolve()
    if not area.is_dir() or not area.is_relative_to(repo.resolve()):
        raise ScratchRefused(f"the scratch area {repo / '.scratch'} is missing or outside the repo")
    path = (repo / ".scratch" / name).resolve()
    if not path.is_relative_to(area) or path == area:
        raise ScratchRefused(f".scratch/{name} resolves outside the scratch area")
    if must_exist and not path.is_dir():
        raise ScratchRefused(f".scratch/{name} is missing; the niche-scan thread writes its notes there")
    return path


def collect_notes(inbox: Path) -> list[Path]:
    """The regular `YYYY-MM-DD-HHMM.md` files in the inbox, sorted; links, junctions and other names are left alone."""
    return sorted(
        p for p in inbox.iterdir() if NOTE_NAME.fullmatch(p.name) and not p.is_symlink() and p.is_file()
    )


def step(runner: Runner, name: str, args: list[str], cwd: Path, timeout: int) -> subprocess.CompletedProcess:
    """Run one step's command; StepFailed names the step on an error, a timeout or a missing program."""
    try:
        return runner(args, cwd=cwd, capture_output=True, encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        raise StepFailed(f"{name}: timed out after {timeout} s") from None
    except OSError as exc:
        raise StepFailed(f"{name}: could not start {args[0]} ({type(exc).__name__})") from None


def check(done: subprocess.CompletedProcess, name: str) -> None:
    if done.returncode != 0:
        tail = " | ".join((done.stdout or "").strip().splitlines()[-3:] + (done.stderr or "").strip().splitlines()[-3:])
        raise StepFailed(f"{name}: exit {done.returncode}: {tail}")


def checkout(repo: Path, tree: Path, runner: Runner) -> None:
    """Step 1: create the worktree, or reset the one already there, to `origin/main` on the scratch branch."""
    if tree.exists():
        if not (tree / ".git").is_file():  # not a worktree: git -C would act on the main checkout instead
            raise ScratchRefused(f"{tree} is not a git worktree; move it aside and run again")
        args = ["git", "checkout", "--force", "-B", BRANCH, BASE]
        check(step(runner, "reset worktree", args, tree, GIT_TIMEOUT), "reset worktree")
    else:
        check(step(runner, "prune worktrees", ["git", "worktree", "prune"], repo, GIT_TIMEOUT), "prune worktrees")
        args = ["git", "worktree", "add", "-B", BRANCH, str(tree), BASE]
        check(step(runner, "create worktree", args, repo, GIT_TIMEOUT), "create worktree")
    log(f"worktree at {BASE} on {BRANCH}")


def commit(tree: Path, names: list[str], runner: Runner) -> None:
    """Step 3: add only the copied notes and commit them locally, unless they were all there already."""
    paths = [(NOTES_DIR / n).as_posix() for n in names]
    check(step(runner, "add notes", ["git", "add", "--", *paths], tree, GIT_TIMEOUT), "add notes")
    staged = step(runner, "check staged", ["git", "diff", "--cached", "--quiet"], tree, GIT_TIMEOUT)
    if staged.returncode == 0:
        log("nothing new to commit")
        return
    message = f"Niche scan notes: {', '.join(n.removesuffix('.md') for n in names)}"
    check(step(runner, "commit", ["git", "commit", "-m", message, "--", *paths], tree, GIT_TIMEOUT), "commit")
    log(f"committed {len(names)} note(s) locally")


def run(repo: Path = REPO, runner: Runner = subprocess.run) -> int:
    try:
        inbox = resolve_scratch(repo, INBOX)
        tree = resolve_scratch(repo, WORKTREE, must_exist=False)
        done = resolve_scratch(repo, f"{INBOX}/done", must_exist=False)
        notes = collect_notes(inbox)
        if not notes:
            log("no notes in the inbox, nothing to do")
            return 0
        checkout(repo, tree, runner)
        target = (tree / NOTES_DIR).resolve()
        if not target.is_relative_to(tree):
            raise ScratchRefused(f"{NOTES_DIR.as_posix()} in the worktree resolves outside it")
        target.mkdir(parents=True, exist_ok=True)
        for note in notes:
            shutil.copyfile(note, target / note.name)
        log(f"copied {len(notes)} note(s)")
        commit(tree, [n.name for n in notes], runner)
        tests = [sys.executable, "-m", "pytest", "-q"]
        check(step(runner, "pytest", tests, tree, PYTEST_TIMEOUT), "pytest")
        log("pytest passed")
        done.mkdir(exist_ok=True)
        for note in notes:
            note.replace(done / note.name)
        log(f"moved {len(notes)} note(s) to {INBOX}/done")
        return 0
    except ScratchRefused as exc:
        log(f"refused: {exc}")
        return 2
    except StepFailed as exc:
        log(f"failed at {exc}; the inbox is left as it was")
        return 1
    except OSError as exc:
        log(f"failed: {type(exc).__name__}: {exc}; the inbox is left as it was")
        return 1


def main(argv: list[str] | None = None) -> int:
    if sys.argv[1:] if argv is None else argv:
        log("takes no arguments (one exact allow rule covers it, #1342)")
        return 2
    return run()


if __name__ == "__main__":
    sys.exit(main())
