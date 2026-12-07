"""Office health check: `gh`, the Office ops issue and ticket, and the reads behind the timer and review desk lines.

Moved from scripts/office_health.py (#1772), which re-exports these names. report(), read_open_prs() and
release_check() stay there and look up `gh`, `ops_issue` and `file_ticket` on that module, so tests that patch
them still work."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import office_bots  # noqa: E402  (who the office is, on GitHub and on Gitea)
from office_health_pr import when  # noqa: E402
from office_health_rules import BOTS, MARKER, OPS_LABEL, REVIEW_WORKFLOW, TICKET_AFTER, TICKET_PREFIX  # noqa: E402
from office_health_runs import newest_claude_success  # noqa: E402
from office_health_state import evidence_line, signal_key  # noqa: E402


def ops_issue(repo: str) -> tuple[int, int | None, str]:
    """The Office ops issue, the health check's comment on it (id or None) and that comment's body."""
    number = office_bots.ops_issue_number(gh, repo, OPS_LABEL)
    if not number:
        return 0, None, ""
    pages = json.loads(gh("api", "--paginate", "--slurp", f"repos/{repo}/issues/{number}/comments?per_page=100")
                       or "[]")
    mine = [c for page in pages for c in page
            if (c.get("user") or {}).get("login") in BOTS and (c.get("body") or "").startswith(MARKER)]
    return number, (mine[-1]["id"] if mine else None), (mine[-1]["body"] if mine else "")


def file_ticket(repo: str, key: str, lines: list[str]) -> int:
    """Open one "Bug: Office health: <key>" ticket, or find the open one. Returns its number."""
    title = TICKET_PREFIX + key
    found = json.loads(gh("issue", "list", "-R", repo, "--state", "open", "--search", f'in:title "{title}"',
                          "--json", "number,title") or "[]")
    for issue in found:
        if issue.get("title") == title:
            return issue["number"]
    evidence = "\n".join(f"- {evidence_line(line)}" for line in lines if signal_key(line) == key)
    # The office never builds this on its own (the word "workflow" keeps it off its list): the fix is
    # often a workflow change, and it needs a Claude session or the on-call manager.
    body = (f"The health check has seen this for {TICKET_AFTER} checks in a row (about 45 minutes), and its "
            f"own fixes didn't clear it.\n\n{evidence}\n\nFind the root cause, fix it (often a workflow change), "
            "and add the incident to `docs/office-runbook.md`. Found by `scripts/office_health.py` (#469).")
    url = gh("issue", "create", "-R", repo, "--title", title, "--label", "bug", "--body", body).strip()
    return int(url.rsplit("/", 1)[-1])


def read_plan(path: str) -> dict | None:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def last_run(repo: str, workflow: str) -> datetime | None:
    try:
        found = json.loads(gh("run", "list", "-R", repo, "--workflow", workflow, "--limit", "1",
                              "--json", "createdAt") or "[]")
    except (subprocess.CalledProcessError, ValueError) as err:
        print(f"Could not read the runs of {workflow}: {err}", file=sys.stderr)
        return datetime.now(timezone.utc)  # unknown is not late, so one API hiccup starts nothing
    return when(found[0]["createdAt"]) if found else None


def recent_reviews(repo: str, since: datetime) -> list[dict] | None:
    """Review desk runs started since then (displayTitle, status, conclusion, createdAt, updatedAt),
    so a PR gets one restart in that time and a desk that failed (a usage limit, say) is not started
    again every 15 minutes. A desk run counts as busy, and its PR is left alone, unless it completed,
    its conclusion is in FAILED and it finished before the newest successful Claude run (see
    claude_successes): then the usage stop is over and the PR gets a fresh desk at the next check,
    not after the window (the 27 Oct incident). Cancelled, running, queued and successful desks stay
    busy. None if they can't be read."""
    try:
        found = json.loads(gh("run", "list", "-R", repo, "--workflow", REVIEW_WORKFLOW, "--created",
                              f">={since:%Y-%m-%dT%H:%M:%SZ}", "--limit", "200", "--json",
                              "displayTitle,status,conclusion,createdAt,updatedAt") or "[]")
    except (subprocess.CalledProcessError, ValueError):
        return None
    return found if isinstance(found, list) else None


def claude_successes(repo: str, since: datetime) -> datetime | None:
    """The newest successful Claude run since then, or None if there is none or runs can't be read."""
    try:
        found = json.loads(gh("run", "list", "-R", repo, "--created", f">={since:%Y-%m-%dT%H:%M:%SZ}",
                              "--status", "success", "--limit", "300", "--json",
                              "workflowName,conclusion,updatedAt") or "[]")
    except (subprocess.CalledProcessError, ValueError):
        return None
    return newest_claude_success(found) if isinstance(found, list) else None


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout
