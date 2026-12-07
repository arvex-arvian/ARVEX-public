"""Reading the office's review comments, for scripts/approver_shortcut.py: the comment pages, one role's comments
by the bot, the "Reviewed: <sha>" line and the last VERDICT line, the way the approval gate reads them.
approver_shortcut.py re-exports these names.
"""

from __future__ import annotations

import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import office_bots  # noqa: E402  (who the office is, on GitHub and on Gitea)

_APPROVE = re.compile(r"VERDICT: APPROVE([ .,:;!].*|—.*)?")


def load_comments(text: str) -> list[dict]:
    """The comments from one JSON array or several concatenated pages."""
    decoder, pos, out = json.JSONDecoder(), 0, []
    text = text.strip()
    while pos < len(text):
        page, pos = decoder.raw_decode(text, pos)
        while pos < len(text) and text[pos].isspace():
            pos += 1
        out.extend(page if isinstance(page, list) else [page])
    return [c for c in out if isinstance(c, dict)]


def role_comments(comments: list[dict], role: str) -> list[dict]:
    """One role's comments by the bot ("### <role>" heading), oldest first."""
    bots = office_bots.commenters()
    return [c for c in comments
            if (c.get("user") or {}).get("login") in bots and str(c.get("body", "")).startswith(f"### {role}")]


def approver_verdicts(comments: list[dict]) -> list[dict]:
    """Approver comments by the bot, oldest first."""
    return role_comments(comments, "approver")


def reviews(body: str, sha: str) -> bool:
    lines = [line.rstrip() for line in body.replace("\r", "").split("\n")]
    return f"Reviewed: {sha}" in lines


def is_approve(body: str) -> bool:
    verdicts = [line.rstrip() for line in body.replace("\r", "").split("\n") if line.startswith("VERDICT:")]
    if not verdicts:
        return False
    last = verdicts[-1]
    return bool(_APPROVE.fullmatch(last)) and "CHANGES REQUESTED" not in last
