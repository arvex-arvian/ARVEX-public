"""Test checklist (#2279), the Gitea reads: merged PRs, each line's notes, closed epics and the owner's login.

`call(method, path, body=None)` is the shared Gitea client (import_bundles.call, with a timeout). The merged-PR read
is required, so its errors are raised to the round. Each notes read is optional and fails alone (lesson 16): the
line falls back to the PR title, and `budget_ok()` stops new notes reads once the round has used its time (lesson 23).
"""
from __future__ import annotations

import base64
import re
import urllib.error
import urllib.parse

import test_checklist_build as build


def merged_since(call, since: float, pages: int = 10) -> list[dict]:
    """PRs merged after `since`. Newest update first, so the read stops at the first page older than `since`."""
    out = []
    for page in range(1, pages + 1):
        batch = call("GET", f"/pulls?state=closed&sort=recentupdate&limit=50&page={page}") or []
        out += [p for p in batch if p.get("merged") and p.get("merged_at") and build.when(p["merged_at"]) > since]
        if len(batch) < 50 or all(build.when(p["updated_at"]) <= since for p in batch if p.get("updated_at")):
            break
    return out


def notes(call, log, feat: build.Feature, budget_ok) -> build.Feature:
    """Fills `feat`'s title, try, where and expect from its ticket, the QA manual checklist or the changelog bullet."""
    body = ""
    for n in feat.tickets:
        if not budget_ok():
            break
        try:
            issue = call("GET", f"/issues/{n}") or {}
        except Exception as err:  # noqa: BLE001 - optional: the PR title stays
            log(f"test checklist: ticket #{n} unread ({type(err).__name__})")
            break
        if issue.get("pull_request"):  # the link named a PR, not a ticket: it stays a line without tickets
            feat.key = f"pr:#{n}"
        else:
            feat.title, body = issue.get("title") or feat.title, issue.get("body") or ""
    step = None
    for pr in reversed(feat.prs):  # the newest PR describes the feature as it is now
        if step or not budget_ok():
            break
        try:
            step = build.qa_step([c.get("body") or "" for c in call("GET", f"/issues/{pr}/comments") or []])
            step = step or changelog(call, pr)
        except Exception as err:  # noqa: BLE001 - optional
            log(f"test checklist: notes of PR #{pr} unread ({type(err).__name__})")
    return build.fill(feat, step, body)


def changelog(call, pr: int) -> str | None:
    """The PR's own changelog bullet, read at its merge commit: a release deletes the fragments from main."""
    info = call("GET", f"/pulls/{pr}") or {}
    ref = info.get("merge_commit_sha") or (info.get("head") or {}).get("sha")
    for f in call("GET", f"/pulls/{pr}/files?limit=50") or []:
        name = f.get("filename") or ""
        if ref and re.fullmatch(r"changelog\.d/[\w.-]+\.md", name) and not name.endswith("README.md"):
            got = call("GET", f"/contents/{urllib.parse.quote(name)}?ref={ref}") or {}
            text = base64.b64decode(got.get("content") or "").decode("utf-8", "replace")
            return build.changelog_step(text)
    return None


def main_done(call, since: float) -> bool:
    """A milestone or an `epic` ticket closed after `since`: a main feature landed."""
    for path in ("/milestones?state=closed&limit=50", "/issues?state=closed&type=issues&labels=epic&limit=50"):
        if any(i.get("closed_at") and build.when(i["closed_at"]) > since for i in call("GET", path) or []):
            return True
    return False


def open_checklist(call) -> dict | None:
    """The open checklist issue, if one is open (found again after a state file was lost). Only one this script's
    bot opened: a look-alike opened by anyone else would let its ticked boxes close tickets as tested."""
    me = ((call("GET", "/user") or {}).get("login") or "").lower()
    for i in call("GET", "/issues?state=open&type=issues&labels=feature&limit=50&q=Test%20checklist") or []:
        author = ((i.get("user") or {}).get("login") or "").lower()
        if me and author == me and re.fullmatch(rf"{build.TITLE} \d{{4}}-\d\d-\d\d", i.get("title") or ""):
            return i
    return None


def owner(call) -> str:
    """Dilshan's Gitea login: the OFFICE_OWNER Actions variable, as the digest guard reads it."""
    try:
        return ((call("GET", "/actions/variables/OFFICE_OWNER") or {}).get("data") or "").strip() or "dilshan"
    except urllib.error.HTTPError as err:
        if err.code == 404:
            return "dilshan"
        raise
