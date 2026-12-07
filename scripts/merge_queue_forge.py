"""The merge queue's Gitea calls (moved out of scripts/merge_queue.py in #1773).

scripts/merge_queue.py re-exports the names here, so `from scripts.merge_queue import GiteaForge` keeps working.
"""

from __future__ import annotations

import re
from typing import Any

from arvex.watch.gitea import GiteaError
from arvex.watch.merge_queue import BASE, CiState, ForgeDown, GateState, QueuedPr, parse_ci, parse_gate, parse_pr
from arvex.watch.office_read import PAUSED_LABEL, parse_paused

PAGE = 50
MAX_PAGES = 10
FIXER = "office-conflicts.yml"
GATE = "approval-gate.yml"
MERGEABLE_REFUSALS = frozenset({405, 409, 422})  # Gitea's "not now": head moved, not mergeable, checks missing
_CLOSES = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?) #\d{1,6}\b", re.IGNORECASE)


class GiteaForge:
    """The queue's Gitea calls. Any failure on a read raises ForgeDown; the merge says False when Gitea refuses it."""

    def __init__(self, gitea: Any) -> None:
        self._gitea = gitea
        self._labels: dict[str, int] = {}

    async def _call(self, method: str, path: str, params: dict[str, Any] | None = None, body: Any = None) -> Any:
        try:
            return await self._gitea.call(method, path, params, body)
        except GiteaError as exc:
            raise ForgeDown(f"{method} {path.split('?')[0]} failed ({exc.status or 'unreachable'})") from None

    async def _pages(self, path: str, params: dict[str, Any] | None = None) -> list[Any]:
        found: list[Any] = []
        for page in range(1, MAX_PAGES + 1):
            batch = await self._call("GET", path, {**(params or {}), "limit": PAGE, "page": page})
            if not isinstance(batch, list):
                raise ForgeDown(f"{path} came back in an odd shape")
            found += batch
            if len(batch) < PAGE:
                return found
        raise ForgeDown(f"{path} is longer than {MAX_PAGES} pages")

    async def open_prs(self) -> list[QueuedPr]:
        return [pr for item in await self._pages("/pulls", {"state": "open"}) if (pr := parse_pr(item)) is not None]

    async def main_sha(self) -> str:
        answer = await self._call("GET", f"/branches/{BASE}")
        sha = (answer.get("commit") or {}).get("id") if isinstance(answer, dict) else None
        if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise ForgeDown(f"{BASE}'s head came back in an odd shape")
        return sha

    async def ci_state(self, sha: str) -> CiState:
        return parse_ci(await self._call("GET", "/actions/workflows/ci.yml/runs", {"head_sha": sha, "limit": PAGE}))

    async def gate_state(self, sha: str) -> GateState:
        return parse_gate(await self._call("GET", f"/commits/{sha}/status", {"limit": PAGE}))

    async def issue_comments(self, pr: int) -> list[dict]:
        return [c for c in await self._pages(f"/issues/{pr}/comments") if isinstance(c, dict)]

    async def post_comment(self, pr: int, body: str) -> None:
        await self._call("POST", f"/issues/{pr}/comments", body={"body": body})

    async def add_label(self, pr: int, label: str) -> None:
        if label not in self._labels:
            for item in await self._pages("/labels"):
                if isinstance(item, dict) and isinstance(item.get("id"), int) and isinstance(item.get("name"), str):
                    self._labels[item["name"]] = item["id"]
        if label not in self._labels:
            raise ForgeDown(f"no {label} label")
        await self._call("POST", f"/issues/{pr}/labels", body={"labels": [self._labels[label]]})

    async def merge(self, pr: int, head_sha: str) -> bool:
        """A squash merge of exactly `head_sha` (Gitea refuses it if the head moved), closing what the PR closes."""
        answer = await self._call("GET", f"/pulls/{pr}")
        text = answer.get("body") if isinstance(answer, dict) else None
        closes = " ".join(sorted({m.group(0) for m in _CLOSES.finditer(text or "")})) or "No linked issue."
        body = {"Do": "squash", "head_commit_id": head_sha, "delete_branch_after_merge": False,
                "merge_message_field": f"{closes}\n\nMerged by the merge queue after the approver approved it."}
        try:
            await self._gitea.call("POST", f"/pulls/{pr}/merge", None, body)
        except GiteaError as exc:
            if exc.status in MERGEABLE_REFUSALS:
                return False
            raise ForgeDown(f"POST /pulls/{pr}/merge failed ({exc.status or 'unreachable'})") from None
        return True

    async def _dispatch(self, workflow: str) -> None:
        await self._call("POST", f"/actions/workflows/{workflow}/dispatches", body={"ref": BASE})

    async def dispatch_fixer(self) -> None:
        await self._dispatch(FIXER)

    async def dispatch_gate(self) -> None:
        await self._dispatch(GATE)

    async def office_paused(self) -> bool | None:
        try:
            answer = await self._gitea.call("GET", "/issues", {"state": "open", "type": "issues",
                                                               "labels": PAUSED_LABEL, "limit": 1})
        except GiteaError:
            return None  # unknown counts as paused
        return parse_paused(answer)
