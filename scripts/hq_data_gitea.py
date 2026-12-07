"""HQ's plain Gitea reads: one issue's comments, the open issues with a label, and the timers' last runs (#1197).
Read only (GITEA_URL, GITEA_TOKEN, GITHUB_REPOSITORY). scripts/hq_data.py re-exports these names (moved here in
#1772); its callers look them up there, so tests that patch them on hq_data still take effect."""

from __future__ import annotations

import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from office_health import TIMER_GROUPS  # noqa: E402  (the same timer check the health run makes)


# ---- INBOX ---------------------------------------------------------------------------------------------------
def gitea_comments(number: int, timeout: float = 60) -> list[dict]:
    """The comments on one issue, oldest first (read only, same environment as gitea_issues)."""
    base, repo = os.environ["GITEA_URL"].rstrip("/"), os.environ["GITHUB_REPOSITORY"]
    req = urllib.request.Request(f"{base}/api/v1/repos/{repo}/issues/{int(number)}/comments",
                                 headers={"Authorization": f"token {os.environ['GITEA_TOKEN']}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        items = json.loads(resp.read().decode("utf-8"))
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


def gitea_issues(label: str) -> list[dict]:
    """Every open issue with `label`, page by page (GITEA_URL, GITEA_TOKEN, GITHUB_REPOSITORY)."""
    base, repo = os.environ["GITEA_URL"].rstrip("/"), os.environ["GITHUB_REPOSITORY"]
    out: list[dict] = []
    for page in range(1, 21):
        query = urllib.parse.urlencode({"state": "open", "type": "issues", "labels": label, "limit": 50, "page": page})
        req = urllib.request.Request(f"{base}/api/v1/repos/{repo}/issues?{query}",
                                     headers={"Authorization": f"token {os.environ['GITEA_TOKEN']}"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            items = json.loads(resp.read().decode("utf-8"))
        out.extend(i for i in items if isinstance(i, dict))
        if len(items) < 50:
            break
    return out


# ---- OFF timers (#1197) ---------------------------------------------------------------------------------------
def gitea_last_runs() -> dict[str, datetime | None]:
    """The newest run time of each timer that feeds a MAP group, from Gitea's runs list (newest first)."""
    base, repo = os.environ["GITEA_URL"].rstrip("/"), os.environ["GITHUB_REPOSITORY"]
    last: dict[str, datetime | None] = dict.fromkeys(TIMER_GROUPS)
    for page in range(1, 11):
        req = urllib.request.Request(f"{base}/api/v1/repos/{repo}/actions/runs?limit=50&page={page}",
                                     headers={"Authorization": f"token {os.environ['GITEA_TOKEN']}"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        runs = body.get("workflow_runs", []) if isinstance(body, dict) else []
        for run in runs:
            name = str(run.get("path") or run.get("workflow_id") or "").split("@")[0].rsplit("/", 1)[-1]
            stamp = run.get("created_at") or run.get("created") or run.get("started_at")
            if name in last and last[name] is None and stamp:
                when = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
                last[name] = when if when.tzinfo else when.replace(tzinfo=timezone.utc)  # naive stamp = UTC
        if len(runs) < 50 or all(v is not None for v in last.values()):
            break
    return last
