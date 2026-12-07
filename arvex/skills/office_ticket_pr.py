"""The open PR of one ticket and its checks, for "what is ticket N?" (#1720). GET only, reads via the caller's `get`."""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable
from typing import Any

from ..watch.gitea import GiteaError
from .office_status import GITEA_PAGE
from .office_tickets_lines import ci_newest, ci_red

log = logging.getLogger(__name__)

Get = Callable[[str, dict[str, Any] | None], Awaitable[Any]]  # (path, params) -> JSON; raises GiteaError

NO_CHECKS = ", but I couldn't read its checks"
_SHA = re.compile(r"[0-9a-f]{7,64}")


async def pr_for(get: Get, n: int) -> dict | None:
    """The newest open PR for ticket n, None when there is none or the list can't be read."""
    try:
        prs = await get("/pulls", {"state": "open", "limit": GITEA_PAGE, "page": 1})
    except GiteaError as exc:
        log.debug("Ticket %s: the open PRs weren't read (%s)", n, exc.status)
        return None
    if not isinstance(prs, list):
        return None
    prs = [p for p in prs if isinstance(p, dict) and isinstance(p.get("number"), int)]
    on_branch = [p for p in prs if (p.get("head") or {}).get("ref") == f"office/issue-{n}"]
    named = [p for p in prs if re.search(rf"#{n}(?!\d)", str(p.get("title") or ""))]
    found = on_branch or named
    return max(found, key=lambda p: p["number"]) if found else None


async def checks_of(get: Get, pr: dict) -> str:
    """" with green checks", " with red checks", " with checks still running", or NO_CHECKS."""
    sha = (pr.get("head") or {}).get("sha")
    if not isinstance(sha, str) or not _SHA.fullmatch(sha):  # it goes into a path
        return NO_CHECKS
    try:
        combined = await get(f"/commits/{sha}/status", None)
    except GiteaError as exc:
        log.debug("PR %s: the checks weren't read (%s)", pr["number"], exc.status)
        return NO_CHECKS
    if not isinstance(combined, dict):
        return NO_CHECKS
    if ci_red(combined):
        return " with red checks"
    results = ci_newest(combined)
    if results and all(s.get("status") == "success" for s in results):
        return " with green checks"
    return " with checks still running"
