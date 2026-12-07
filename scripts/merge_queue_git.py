"""The merge queue's git work in its own clone: catch-up and approval carry (moved out of merge_queue.py in #1773).

scripts/merge_queue.py re-exports the names here, so `from scripts.merge_queue import LocalGit` keeps working.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
from collections.abc import Callable
from pathlib import Path

from arvex.watch.merge_queue import BASE, Approval, CatchUp, ForgeDown
from scripts.approver_shortcut import carried_comment, carry_forward, existing

GIT_TIMEOUT = 60  # seconds per git command (fetch and push go over the network)

Runner = Callable[[list[str]], subprocess.CompletedProcess]


class LocalGit:
    """Catch-up and approval carry in a dedicated clone. Plain `git push` only: never --force, never a + refspec."""

    def __init__(self, clone: Path, run: Runner | None = None) -> None:
        self.clone = clone
        self._run = run or self._subprocess

    def _subprocess(self, args: list[str]) -> subprocess.CompletedProcess:
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}  # a missing credential fails, it never waits for a person
        try:
            return subprocess.run(["git", *args], cwd=self.clone, capture_output=True, text=True, env=env,
                                  timeout=GIT_TIMEOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ForgeDown(f"git {args[0]} failed ({type(exc).__name__})") from None

    def _git(self, *args: str) -> str:
        done = self._run(list(args))
        if done.returncode != 0:
            raise ForgeDown(f"git {args[0]} failed (exit {done.returncode})")
        return done.stdout.strip()

    def _catch_up(self, branch: str, head_sha: str) -> CatchUp:
        self._git("fetch", "--no-tags", "--quiet", "origin", f"+refs/heads/{BASE}:refs/remotes/origin/{BASE}",
                  f"+refs/heads/{branch}:refs/remotes/origin/{branch}")
        main = self._git("rev-parse", f"refs/remotes/origin/{BASE}")
        if self._git("rev-parse", f"refs/remotes/origin/{branch}") != head_sha:
            return CatchUp("moved", head_sha, main)
        if self._run(["merge-base", "--is-ancestor", main, head_sha]).returncode == 0:
            return CatchUp("current", head_sha, main)
        self._git("checkout", "--quiet", "--force", "--detach", head_sha)
        merged = self._run(["merge", "--no-ff", "--no-edit", "-m", f"Merge {BASE} into {branch} (merge queue)", main])
        if merged.returncode != 0:
            unmerged = self._run(["diff", "--name-only", "--diff-filter=U"]).stdout.strip()
            self._run(["merge", "--abort"])
            if not unmerged:
                raise ForgeDown(f"git merge failed (exit {merged.returncode}) without a conflict")
            return CatchUp("conflict", head_sha, main)
        new_head = self._git("rev-parse", "HEAD")
        pushed = self._run(["push", "--porcelain", "origin", f"HEAD:refs/heads/{branch}"])
        if pushed.returncode != 0:
            if "rejected" in pushed.stdout + pushed.stderr:
                return CatchUp("moved", head_sha, main)  # someone pushed since the fetch: next tick
            raise ForgeDown(f"git push failed (exit {pushed.returncode})")
        return CatchUp("pushed", new_head, main)

    async def catch_up(self, branch: str, head_sha: str) -> CatchUp:
        return await asyncio.to_thread(self._catch_up, branch, head_sha)

    def _approval(self, comments: list[dict], head_sha: str) -> Approval:
        if existing(comments, head_sha)["found"]:
            return Approval("held")
        cwd = os.getcwd()
        try:
            os.chdir(self.clone)  # carry_forward runs git in the working directory
            result = carry_forward(comments, head_sha, f"origin/{BASE}")
        except (OSError, subprocess.CalledProcessError) as exc:
            return Approval("no", f"could not check ({type(exc).__name__})")
        finally:
            os.chdir(cwd)
        if not result["found"]:
            return Approval("no", str(result.get("reason", "")))
        return Approval("carry", comment=carried_comment(head_sha, result, f"ci.yml is green on {head_sha[:7]}."))

    async def approval(self, comments: list[dict], head_sha: str) -> Approval:
        return await asyncio.to_thread(self._approval, comments, head_sha)
