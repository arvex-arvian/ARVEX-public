"""The office dashboard's reads from the GitHub or Gitea API (#1711). Moved out of scripts/office_dashboard.py, which
re-exports every name here. gh_pages() looks gitea_get and WARNINGS up on that module, where tests patch them."""

from __future__ import annotations

import json
import os
import re
import subprocess
import urllib.request
from pathlib import Path

from office_dashboard_base import dash

MAX_PAGES = 80


def gitea_get(path: str) -> list | dict:
    """One page from the self-hosted Gitea API (GITEA_URL, GITEA_TOKEN), shaped like GitHub's."""
    # Gitea names two of GitHub's list parameters differently.
    path = path.replace("per_page=", "limit=").replace("sort=updated&direction=desc", "sort=recentupdate")
    req = urllib.request.Request(f"{os.environ['GITEA_URL'].rstrip('/')}/api/v1/{path}",
                                 headers={"Authorization": f"token {os.environ['GITEA_TOKEN']}"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read())


def gitea_job_log(repo: str, job_id: int) -> str:
    base = os.environ["GITEA_URL"].rstrip("/")
    req = urllib.request.Request(f"{base}/api/v1/repos/{repo}/actions/jobs/{job_id}/logs",
                                 headers={"Authorization": f"token {os.environ['GITEA_TOKEN']}"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.read().decode("utf-8", "replace")


def workflow_names() -> dict[str, str]:
    """Workflow file -> its `name:`, since Gitea's run listing gives only the file."""
    names = {}
    for f in (Path(__file__).resolve().parent.parent / ".github" / "workflows").glob("*.yml"):
        found = re.search(r"^name:\s*(.+)$", f.read_text(encoding="utf-8"), re.MULTILINE)
        names[f.name] = found.group(1).strip().strip("'\"") if found else f.stem
    return names


def like_github(item: dict, names: dict[str, str]) -> dict:
    """Fill the few fields where Gitea's answer differs from GitHub's."""
    if item.get("pull_request") is None:
        item.pop("pull_request", None)  # Gitea sends null on plain issues; GitHub leaves it out
    if "path" in item and "head_sha" in item and not item.get("name"):
        item["name"] = names.get(item["path"].split("@")[0].rsplit("/", 1)[-1], item["path"])
    # Gitea answers with the address it was asked on (127.0.0.1); the page needs the one the phone can open.
    local, web = os.environ["GITEA_URL"].rstrip("/"), (os.environ.get("GITEA_WEB") or "").rstrip("/")
    if web and str(item.get("html_url", "")).startswith(local + "/"):
        item["html_url"] = web + item["html_url"][len(local):]
    return item


def gh_pages(path: str, key: str | None = None, *, stop=None) -> list[dict]:
    """Every item of a paginated GitHub (or Gitea, when GITEA_URL is set) API list, newest
    first, stopping at the first page where `stop(item)` is true for the last item."""
    gitea = bool(os.environ.get("GITEA_URL"))
    names = workflow_names() if gitea else {}
    size = 50 if gitea else 100  # Gitea's default cap on one page
    out: list[dict] = []
    for page in range(1, MAX_PAGES + 1):
        if page == MAX_PAGES:
            dash().WARNINGS.append(f"Only the first {len(out)} items of {path.split('?')[0]} were read.")
            break
        sep = "&" if "?" in path else "?"
        if gitea:
            items = dash().gitea_get(f"{path}{sep}per_page={size}&page={page}")
        else:
            raw = subprocess.run(["gh", "api", f"{path}{sep}per_page=100&page={page}"], check=True,
                                 capture_output=True, text=True).stdout
            items = json.loads(raw)
        items = items[key] if key else items
        full, last = len(items) == size, items[-1] if items else None
        if gitea:
            # Tickets copied over from GitHub ("[GitHub #N]", "[GitHub PR #N]") are history, not work done here.
            items = [like_github(i, names) for i in items if not str(i.get("title", "")).startswith("[GitHub")]
        out += items
        if not full or (stop and last and stop(last)):
            break
    return out
