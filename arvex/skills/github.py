"""GitHub by voice, read-only: "tell me when PR 42's checks finish", "...is merged", "any reviews on my PRs?".

Needs GITHUB_TOKEN (a read-only, fine-grained token) and ARVEX_GITHUB_REPO (owner/name). Without a
token it says so and makes no request. The watchers go in the one list of the `watch` skill, so
"what are you watching?" and "stop watching PR 42" cover them. Nothing here writes to GitHub.
"""

from __future__ import annotations

import logging
import re

from ..watch import TooManyWatchers, WatchList, words
from ..watch.github import GitHubClient, GitHubError, count_word, pr_checks_done, pr_merged, review_summary
from . import Skill, SkillContext, env_str
from .watch import _FILLER, WatchSkill

log = logging.getLogger(__name__)

_INTERVAL = 60.0
_MAX_WORDS = 12
_PR = r"(?:the )?(?:pr|pull request) (\d{1,6})"
_TELL = r"(?:tell|let) me (?:know )?when "
_CHECKS = re.compile(_TELL + _PR + r"s? (?:checks (?:finish|finishes|are done|are finished|are complete|complete)"
                     r"|(?:ci|tests) (?:finish|finishes|is done|are done|is finished|completes))")
_MERGED = re.compile(_TELL + _PR + r"s? (?:is |gets |has been |was )?merged")
_REVIEWS = re.compile(
    r"(?:have i (?:got|had) |are there )?any (?:new )?reviews (?:on|for) my (?:open )?(?:prs|pull requests)")
_STOP = re.compile(r"stop watching " + _PR)
_REPO = re.compile(r"[\w.-]+/[\w.-]+")
_NO_ACCESS = "I haven't been given access to GitHub."
_NO_REPO = "I don't know which GitHub repository to look at."
_UNREACHABLE = "I can't reach GitHub right now."


def _plain(text: str) -> str:
    t = re.sub(r"[^\w\s]", " ", text.lower().replace("'", ""))
    return " ".join(_FILLER.sub(" ", t).split())


class GitHubSkill(Skill):
    name = "github"
    order = 50  # before `watch`, whose "stop watching <x>" would match "stop watching PR 42" by the word "pr"

    def __init__(self) -> None:
        self.client: GitHubClient | None = None
        self.has_token = False

    def setup(self, ctx: SkillContext) -> bool:
        token = env_str("GITHUB_TOKEN", "")
        repo = env_str("ARVEX_GITHUB_REPO", "")
        self.has_token = bool(token)
        if token and _REPO.fullmatch(repo):
            self.client = GitHubClient(token, repo)  # opens no connection until it is used
        elif token:
            log.warning("GITHUB_TOKEN is set but ARVEX_GITHUB_REPO is not owner/name: GitHub watchers are off")
        return True

    async def close(self) -> None:
        if self.client is not None:
            await self.client.close()

    def match(self, text: str) -> tuple[str, int] | None:
        t = _plain(text)
        if not t or len(t.split()) > _MAX_WORDS:
            return None
        if _REVIEWS.fullmatch(t):
            return ("reviews", 0)
        for kind, pattern in (("checks", _CHECKS), ("merged", _MERGED), ("stop", _STOP)):
            if m := pattern.fullmatch(t):
                return (kind, int(m.group(1)))
        return None

    @staticmethod
    def _watchlist(ctx: SkillContext) -> WatchList | None:
        for skill in getattr(ctx.assistant, "skills", None) or []:
            if isinstance(skill, WatchSkill):
                return skill.watchlist_for(ctx)
        return None

    async def run(self, ctx: SkillContext, request: tuple[str, int]) -> str:
        kind, number = request
        if not self.has_token:
            return _NO_ACCESS
        if self.client is None:
            return _NO_REPO
        watchlist = self._watchlist(ctx)
        if watchlist is None:
            return "I can't send alerts right now, so I can't watch anything."
        if kind == "stop":
            return self._stop(watchlist, number)
        if kind == "reviews":
            try:
                return await review_summary(self.client)
            except GitHubError:
                return _UNREACHABLE
        return await self._watch(watchlist, kind, number)

    async def _watch(self, watchlist: WatchList, kind: str, number: int) -> str:
        gh = self.client
        assert gh is not None
        try:
            pr = await gh.get(f"/repos/{gh.repo}/pulls/{number}")
        except GitHubError as exc:
            return f"I can't see PR {number}." if exc.status in (401, 403, 404) else _UNREACHABLE
        closed = pr.get("state") == "closed"
        merged = bool(pr.get("merged"))
        if kind == "merged":
            if merged:
                return f"PR {number} has already been merged."
            if closed:
                return f"PR {number} was closed without merging."
            check, text = pr_merged(gh, number)
            label = f"PR {number} merge"
        else:
            if closed:
                return f"PR {number} is already closed."
            check, text = pr_checks_done(gh, number)
            label = f"PR {number} checks"
        try:
            watchlist.add(label, check, text, interval=_INTERVAL)
        except TooManyWatchers:
            return f"I'm already watching {count_word(watchlist.max_watchers)} things. Stop one first."
        if kind == "merged":
            return f"Okay, I'll tell you when PR {number} is merged."
        return f"Okay, I'll tell you when PR {number}'s checks finish."

    @staticmethod
    def _stop(watchlist: WatchList, number: int) -> str:
        """Cancel every PR watcher for `number`, and only those: other watchers that mention "pr" stay."""
        stopped = 0
        wanted = words(str(number))
        while True:
            newest = next((w for w in watchlist.list() if wanted & words(w.label)), None)
            if newest is None or not newest.label.startswith(f"PR {number} "):
                break
            watchlist.cancel(str(number))
            stopped += 1
        return f"Stopped watching PR {number}." if stopped else f"I'm not watching PR {number}."
