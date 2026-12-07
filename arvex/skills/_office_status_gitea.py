"""Office status: the cached GitHub search and the Gitea reads, as a mixin (split from office_status.py, #1747)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

from ..watch.gitea import GiteaError
from ..watch.github import GitHubError
from ._office_status_lines import asks_line, merged_line, status_line
from ._office_status_text import CACHE_SECONDS, GITEA_PAGE, GITEA_PAGES, GITEA_STATUS_PRS, WAITING, _labels, ci_red


class _OfficeReads:
    """The reads of OfficeStatusSkill: its client, gitea, cache, clock, now and oks are set by the skill."""

    async def _search(self, query: str, per_page: int) -> Any:
        """GET /search/issues for `query` in this repo, cached for a minute. Raises GitHubError."""
        gh = self.client
        assert gh is not None
        q = f"repo:{gh.repo} {query}"
        hit = self._cache.get(q)
        if hit is not None and self._clock() - hit[0] < CACHE_SECONDS:
            return hit[1]
        found = await gh.get("/search/issues", {"q": q, "per_page": per_page})
        if not isinstance(found, dict):
            raise GitHubError(None)
        self._cache[q] = (self._clock(), found)
        return found

    async def _gitea(self, key: str, fetch) -> Any:
        """One Gitea answer, cached for a minute like the GitHub searches. Raises GiteaError."""
        hit = self._cache.get(key)
        if hit is not None and self._clock() - hit[0] < CACHE_SECONDS:
            return hit[1]
        found = await fetch()
        self._cache[key] = (self._clock(), found)
        return found

    async def _open_issues(self) -> list[dict]:
        async def fetch() -> list[dict]:
            out: list[dict] = []
            for page in range(1, GITEA_PAGES + 1):
                batch = await self.gitea.call("GET", "/issues", {"state": "open", "type": "issues",
                                                                 "limit": GITEA_PAGE, "page": page})
                out += [i for i in batch or [] if isinstance(i, dict)]
                if len(batch or []) < GITEA_PAGE:
                    break
            return out
        return await self._gitea("open-issues", fetch)

    async def _red_prs(self) -> int:
        async def fetch() -> int:
            prs = await self.gitea.call("GET", "/pulls", {"state": "open", "limit": GITEA_STATUS_PRS})
            shas = [(p.get("head") or {}).get("sha") for p in prs or [] if isinstance(p, dict)]
            states = await asyncio.gather(*(self.gitea.call("GET", f"/commits/{sha}/status") for sha in shas if sha),
                                          return_exceptions=True)
            return sum(1 for s in states if isinstance(s, dict) and ci_red(s))  # not the approval gate (#1264)
        return await self._gitea("red-prs", fetch)

    async def _queued_runs(self) -> int:
        """Office runs no runner has picked up yet (#1153): status `queued` only, the same rule as
        scripts/office_manager.py (a `waiting` run is held by concurrency or an approval, not by capacity).
        Each run's own status is checked, since an older Gitea ignores the filter and returns every run.
        0 when the list can't be read: the rest of the answer stands."""
        async def fetch() -> int:
            found = await self.gitea.call("GET", "/actions/runs", {"status": "queued", "limit": GITEA_PAGE})
            runs = found.get("workflow_runs") if isinstance(found, dict) else None
            return sum(1 for r in runs or [] if isinstance(r, dict) and r.get("status") == "queued"
                       and str(r.get("path") or "").startswith("office.yml"))
        try:
            return await self._gitea("queued-runs", fetch)
        except GiteaError:
            return 0

    async def _merged_today(self) -> list[dict]:
        midnight = self._now().replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)

        async def fetch() -> list[dict]:
            prs = await self.gitea.call("GET", "/pulls", {"state": "closed", "sort": "recentupdate",
                                                          "limit": GITEA_PAGE})
            return [p for p in prs or [] if isinstance(p, dict) and p.get("merged_at")
                    and datetime.fromisoformat(p["merged_at"].replace("Z", "+00:00")) >= midnight]
        return await self._gitea(f"merged-{midnight:%Y%m%d}", fetch)

    async def _run_gitea(self, kind: str, numbers: bool) -> str:
        try:
            if kind == "status":
                issues, red, queued = await asyncio.gather(self._open_issues(), self._red_prs(),
                                                           self._queued_runs())
                return status_line(issues, red, titles=True, waiting=queued)
            if kind == "merged":
                merged = await self._merged_today()
                return merged_line({"items": merged, "total_count": len(merged)}, numbers)
        except GiteaError:
            return "I can't reach the office's server right now."
        try:  # "waiting": the one-line asks, OK items and tickets (#1060)
            tickets: list[dict] | None = [i for i in await self._open_issues() if _labels(i) & set(WAITING)]
        except GiteaError:
            tickets = None
        return asks_line(self._oks(), tickets)
