"""Read-only GitHub for the PR watchers: "tell me when PR 42's checks finish", "any reviews on my PRs?".

Only GET requests to https://api.github.com. The token goes in the Authorization header of each
request and nowhere else: not in a log line, not in an alert, not in repr(). Redirects are never
followed, so the token can not be sent to another host. Alerts are fixed phrases and numbers;
PR titles and other GitHub text are never spoken.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

import aiohttp

from . import Condition

log = logging.getLogger(__name__)

API = "https://api.github.com"
CALL_TIMEOUT = 2.5  # seconds per call inside a watcher check (a check allows 5 s and makes up to 2 calls)
LOOKUP_TIMEOUT = 4.0  # seconds per call for a spoken lookup
MAX_CHECK_RUNS = 100  # one page; more than this counts as "not yet"
SUMMARY_PRS = 10  # open PRs looked at for "any reviews?"
FAILED = {"failure", "timed_out", "cancelled", "action_required", "startup_failure"}
_NUMBERS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]


class GitHubError(Exception):
    """A GitHub call failed. `status` is the HTTP status, or None for a network error or timeout."""

    def __init__(self, status: int | None = None) -> None:
        super().__init__(f"GitHub error {status}" if status else "GitHub unreachable")
        self.status = status


class GitHubClient:
    def __init__(self, token: str, repo: str,
                 session_factory: Callable[[], aiohttp.ClientSession] | None = None,
                 timeout: float = LOOKUP_TIMEOUT) -> None:
        self._token = token
        self.repo = repo
        self.timeout = timeout
        self._session_factory = session_factory or aiohttp.ClientSession
        self._session: aiohttp.ClientSession | None = None

    def __repr__(self) -> str:
        return f"GitHubClient(repo={self.repo!r})"

    def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = self._session_factory()
        return self._session

    async def get(self, path: str, params: dict[str, Any] | None = None, timeout: float | None = None) -> Any:
        """The JSON answer to GET api.github.com + `path`, or GitHubError. Never follows a redirect."""
        if not path.startswith("/"):
            raise ValueError("A GitHub path starts with /")
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "ARVEX",
        }
        limit = aiohttp.ClientTimeout(total=self.timeout if timeout is None else timeout)
        try:
            async with self._get_session().get(API + path, params=params, headers=headers,
                                               allow_redirects=False, timeout=limit) as resp:
                if resp.status >= 300:  # an error, or a redirect we will not follow
                    raise GitHubError(resp.status)
                return await resp.json()
        except GitHubError as exc:
            log.debug("GitHub call failed with status %s", exc.status)
            raise
        except asyncio.CancelledError:
            raise
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:  # includes a body that is not JSON
            log.debug("GitHub call failed (%s)", type(exc).__name__)
            raise GitHubError(None) from None

    async def close(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()


def count_word(n: int) -> str:
    return _NUMBERS[n] if 0 <= n < len(_NUMBERS) else str(n)


def pr_checks_done(gh: GitHubClient, number: int) -> tuple[Condition, Callable[[], str]]:
    """(condition, alert text): true once every check run on the PR's current head commit has completed."""
    outcome: list[str] = []

    async def check() -> bool:
        pr = await gh.get(f"/repos/{gh.repo}/pulls/{number}", timeout=CALL_TIMEOUT)
        sha = pr["head"]["sha"]  # read fresh every time, so a new push is followed
        runs = await gh.get(f"/repos/{gh.repo}/commits/{sha}/check-runs",
                            {"per_page": MAX_CHECK_RUNS}, timeout=CALL_TIMEOUT)
        items = runs.get("check_runs") or []
        total = runs.get("total_count", 0)
        finished = 0 < total <= MAX_CHECK_RUNS and len(items) == total and all(
            r.get("status") == "completed" for r in items)
        if not finished:
            if pr.get("state") == "closed":
                how = "merged" if pr.get("merged") else "closed"
                outcome[:] = [f"PR {number} was {how} before its checks finished."]
                return True
            return False
        failed = sum(1 for r in items if r.get("conclusion") in FAILED)
        if failed:
            outcome[:] = [f"PR {number}'s checks failed: {count_word(failed)} of {count_word(total)} failed."]
        else:
            outcome[:] = [f"PR {number}'s checks passed."]
        return True

    return check, lambda: outcome[0] if outcome else f"PR {number}'s checks have finished."


def pr_merged(gh: GitHubClient, number: int) -> tuple[Condition, Callable[[], str]]:
    """(condition, alert text): true once the PR is merged, or closed without merging."""
    outcome: list[str] = []

    async def check() -> bool:
        pr = await gh.get(f"/repos/{gh.repo}/pulls/{number}", timeout=CALL_TIMEOUT)
        if pr.get("merged"):
            outcome[:] = [f"PR {number} has been merged."]
        elif pr.get("state") == "closed":
            outcome[:] = [f"PR {number} was closed without merging."]
        return bool(outcome)

    return check, lambda: outcome[0] if outcome else f"PR {number} has been merged."


def _latest_state(reviews: list[dict]) -> str | None:
    """CHANGES_REQUESTED, APPROVED or COMMENTED for one PR, from each reviewer's latest review."""
    latest: dict[str, str] = {}
    for review in reviews:  # oldest first
        who = (review.get("user") or {}).get("login") or "?"
        state = review.get("state")
        if state == "DISMISSED":
            latest.pop(who, None)
        elif state in ("APPROVED", "CHANGES_REQUESTED"):
            latest[who] = state
        elif state == "COMMENTED":
            latest.setdefault(who, state)  # a comment does not undo an approval or a change request
    for state in ("CHANGES_REQUESTED", "APPROVED", "COMMENTED"):
        if state in latest.values():
            return state
    return None


_PHRASES = {"APPROVED": "was approved", "CHANGES_REQUESTED": "has changes requested", "COMMENTED": "has new comments"}


async def review_summary(gh: GitHubClient, limit: int = 5) -> str:
    """One spoken answer on the reviews of Dilshan's open PRs. Raises GitHubError if the search fails."""
    found = await gh.get("/search/issues", {"q": f"is:pr is:open author:@me repo:{gh.repo}", "per_page": SUMMARY_PRS})
    numbers = [i["number"] for i in (found.get("items") or []) if isinstance(i.get("number"), int)][:SUMMARY_PRS]
    answers = await asyncio.gather(
        *(gh.get(f"/repos/{gh.repo}/pulls/{n}/reviews", {"per_page": 100}) for n in numbers), return_exceptions=True)
    lines: list[str] = []
    for n, reviews in zip(numbers, answers, strict=True):
        if isinstance(reviews, asyncio.CancelledError):
            raise reviews
        if isinstance(reviews, BaseException) or not isinstance(reviews, list):
            continue  # one PR we can not read does not spoil the rest
        if state := _latest_state(reviews):
            lines.append(f"PR {n} {_PHRASES[state]}.")
    if not lines:
        return "No new reviews on your open pull requests."
    text = " ".join(lines[:limit])
    if len(lines) > limit:
        text += f" And {len(lines) - limit} more."
    return text
