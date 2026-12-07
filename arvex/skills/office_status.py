"""The office by voice, read-only: "how's the office?", "what got merged today?", "anything waiting on me?".

Uses the same read-only GITHUB_TOKEN and ARVEX_GITHUB_REPO as the `github` skill, and only GET requests
to the GitHub search API: at most two calls per question, in parallel, each with a short timeout. ARVEX
speaks counts and titles only. Titles are GitHub text, so they are cleaned, cut to 12 words and dropped
if they look like a secret; issue and PR bodies, comments and logs are never read.

"Waiting on me" counts open issues labelled `needs-info` or `blocked`. The office has no marker for a
PR held for Dilshan's approval (approved PRs merge themselves), so PRs are not part of that answer.

Since 28 Oct 2026 the office lives on our own Gitea. With ARVEX_GITEA_TOKEN set, the same answers come from it
(#908): open issues for the stage counts, the commit status of open PRs for red checks, PRs merged since midnight,
and tickets labelled needs-info or blocked. GitHub stays the fallback when there is no Gitea token.
On Gitea, "how's the office?" also names up to two tickets in progress by cleaned title, cut to 8 words (#1012).
On Gitea, "what do you need from me?" (and the other "waiting on me" questions) answers with one line per ask
(#1060): the final-OK queue's waiting items, the ones he does by hand, then tickets labelled needs-info or
blocked, at most five. It is only ever a spoken reply, never pushed. A part that can't be read is said so.

The code is split into `_office_status_*` modules next to this one (#1747); every name that moved is imported back.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..autopilot.oks import OkItem
from ..lifeline_base import boot_time
from ..watch.gitea import DEFAULT_REPO, DEFAULT_URL, GiteaClient
from ..watch.github import GitHubClient, GitHubError
from ..watch.needs_info_log import live_line, moved_line
from . import Skill, SkillContext, env_str
from ._office_status_boot import _BOOT, NOT_CHECKED, read_boot_line
from ._office_status_checks import (  # noqa: F401
    LOCAL_CHECK_FILE,
    SELF_CHECK_FILE,
    _waiting_oks,
    read_self_check_ids,
    self_check_lines,
)
from ._office_status_gitea import _OfficeReads
from ._office_status_lines import (  # noqa: F401
    MAX_ASKS,
    NOTHING_NEEDS_YOU,
    OK_POINTER,
    asks_line,
    merged_line,
    status_line,
    waiting_line,
)
from ._office_status_sweep import _LIVE, _SWEPT, read_swept_line
from ._office_status_text import (  # noqa: F401
    _MAX_WORDS,
    _MERGED,
    _STATUS,
    _WAITING,
    BLOCKED_ANY,
    BUILDING_WORDS,
    CACHE_SECONDS,
    CALL_TIMEOUT,
    FAILED_TWICE,
    GITEA_PAGE,
    GITEA_PAGES,
    GITEA_STATUS_PRS,
    IN_PROGRESS,
    IN_REVIEW,
    PAGE,
    SAY_BUILDING,
    SAY_TITLES,
    TITLE_WORDS,
    WAITING,
    _cap,
    _items,
    _labels,
    _total,
    building_names,
    clean_title,
    stage_of,
)
from .github import _NO_ACCESS, _NO_REPO, _REPO, _UNREACHABLE, _plain

log = logging.getLogger(__name__)


class OfficeStatusSkill(_OfficeReads, Skill):
    name = "office_status"

    def __init__(self, clock: Callable[[], float] = time.monotonic,
                 now: Callable[[], datetime] = lambda: datetime.now().astimezone(),
                 oks: Callable[[], list[OkItem] | None] = _waiting_oks, data_dir: Path | None = None,
                 booted: Callable[[], float] = boot_time) -> None:
        self.client: GitHubClient | None = None
        self.data_dir = data_dir  # where the office alarm keeps its state files (#1378); None: not read
        self._oks = oks  # the final-OK queue's waiting items, None when unreadable (a test passes a fake)
        self.gitea: GiteaClient | None = None  # our own server, preferred when ARVEX_GITEA_TOKEN is set (#908)
        self.has_token = False
        self._clock = clock
        self._now = now
        self._booted = booted  # when this PC last started, for "did the office come back?" (#1519)
        self._cache: dict[str, tuple[float, Any]] = {}

    def setup(self, ctx: SkillContext) -> bool:
        gitea_token = env_str("ARVEX_GITEA_TOKEN", "").strip()
        if gitea_token:
            try:
                self.gitea = GiteaClient(env_str("ARVEX_GITEA_URL", DEFAULT_URL).strip() or DEFAULT_URL, gitea_token,
                                         env_str("ARVEX_GITEA_REPO", DEFAULT_REPO).strip() or DEFAULT_REPO)
            except ValueError as exc:
                log.warning("Office status can't use Gitea: %s", exc)
        token = env_str("GITHUB_TOKEN", "")
        repo = env_str("ARVEX_GITHUB_REPO", "")
        self.has_token = bool(token)
        if token and _REPO.fullmatch(repo):
            self.client = GitHubClient(token, repo, timeout=CALL_TIMEOUT)  # opens no connection until it is used
        elif token:
            log.warning("GITHUB_TOKEN is set but ARVEX_GITHUB_REPO is not owner/name: office status is off")
        if self.data_dir is None:
            db_path = getattr(ctx.settings, "db_path", None)
            self.data_dir = Path(db_path).parent if db_path else None
        return True

    async def close(self) -> None:
        if self.client is not None:
            await self.client.close()
        if self.gitea is not None:
            await self.gitea.close()

    def match(self, text: str) -> tuple[str, bool] | None:
        t = _plain(text)
        if not t or len(t.split()) > _MAX_WORDS:
            return None
        if _BOOT.fullmatch(t):
            return ("boot", False)
        if _SWEPT.fullmatch(t):
            return ("swept", False)
        if _LIVE.fullmatch(t):
            return ("live", False)
        numbers = "numbers" in t.split() or t.startswith(("which prs", "which pull requests"))
        for kind, pattern in (("status", _STATUS), ("merged", _MERGED), ("waiting", _WAITING)):
            if pattern.fullmatch(t):
                return (kind, numbers)
        return None

    async def run(self, ctx: SkillContext, request: tuple[str, bool]) -> str:
        if request[0] == "boot":  # the boot check's file only: no network (#1519)
            if self.data_dir is None:
                return NOT_CHECKED
            return await asyncio.to_thread(read_boot_line, self.data_dir, self._booted)
        if request[0] in ("swept", "live"):  # the needs-info sweep's log only: no network (#2373)
            live = request[0] == "live"
            if self.data_dir is None:
                return (live_line if live else moved_line)(None, self._now())
            return await asyncio.to_thread(read_swept_line, self.data_dir, self._now(), live)
        reply = await self._answer(request)
        if request[0] != "status" or self.data_dir is None:
            return reply
        problems = self_check_lines(await asyncio.to_thread(read_self_check_ids, self.data_dir))
        return f"{reply} {problems}" if problems else reply

    async def _answer(self, request: tuple[str, bool]) -> str:
        kind, numbers = request
        if self.gitea is not None:
            return await self._run_gitea(kind, numbers)
        if not self.has_token:
            return _NO_ACCESS
        if self.client is None:
            return _NO_REPO
        try:
            if kind == "status":
                labels = ",".join([IN_PROGRESS, IN_REVIEW, *sorted(BLOCKED_ANY), "office-retried"])
                issues, red = await asyncio.gather(
                    self._search(f"is:issue is:open label:{labels}", PAGE),
                    self._search("is:pr is:open status:failure", 1))
                return status_line(_items(issues), _total(red, []))
            if kind == "merged":
                midnight = self._now().replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
                found = await self._search(f"is:pr is:merged merged:>={midnight:%Y-%m-%dT%H:%M:%SZ}", PAGE)
                return merged_line(found, numbers)
            found = await self._search(f"is:issue is:open label:{','.join(WAITING)}", PAGE)
            return waiting_line(found, numbers)
        except GitHubError:
            return _UNREACHABLE
