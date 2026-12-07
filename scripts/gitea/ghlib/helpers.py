"""Small helpers: times, Link headers, logins, labels, bodies, and GitHub's names on a Gitea answer."""

from __future__ import annotations

import os
import re
import sys
import urllib.parse
from collections.abc import Callable, Iterable
from datetime import datetime, timezone
from typing import Any

from .base import GhError

# ---------------------------------------------------------------- small helpers


def log(message: str) -> None:
    print(f"gh (gitea): {message}", file=sys.stderr)


def utc(value: Any) -> Any:
    """An ISO time as GitHub writes it (UTC, Z), so jq's fromdateiso8601 reads it. Other values pass through."""
    if not isinstance(value, str) or not re.match(r"^\d{4}-\d\d-\d\dT\d\d:\d\d", value):
        return value
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    when = when.astimezone(timezone.utc)
    # Gitea writes "never" (not started, not finished) as year 1 or the 1970 epoch; GitHub writes null.
    return None if when.year <= 1970 else when.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_when(value: str) -> datetime | None:
    if not value:
        return None
    try:
        when = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def compare(op: str, left: datetime | None, right: datetime) -> bool:
    if left is None:
        return False
    return {">=": left >= right, ">": left > right, "<=": left <= right, "<": left < right}.get(op, left >= right)


def split_range(text: str) -> tuple[str, datetime | None]:
    """'>=2026-10-01' -> ('>=', datetime). A bare date means >=."""
    m = re.match(r"^(>=|<=|>|<)?(.+)$", text.strip())
    op, value = (m.group(1) or ">="), m.group(2) if m else text
    return op, parse_when(value)


def link_next(headers: dict[str, str]) -> str | None:
    """The API path and query of the Link header's next page, without the server part.
    Gitea writes its public ROOT_URL there, which may not be the address we call."""
    for part in headers.get("link", "").split(","):
        m = re.search(r'<([^>]+)>\s*;\s*rel="next"', part)
        if m:
            url = urllib.parse.urlparse(m.group(1))
            path = url.path.split("/api/v1/", 1)[-1]
            return f"{path}?{url.query}" if url.query else path
    return None


def login(user: Any) -> dict | None:
    if not isinstance(user, dict):
        return None
    name = user.get("login") or user.get("username") or ""
    return {"login": name, "name": user.get("full_name") or "", "is_bot": False}


# GitHub's names for the workflow bot. On Gitea the office acts as other logins, listed in OFFICE_BOTS
# (scripts/gitea/use-gh.sh sets it from scripts/office_bots.py), so `--author app/github-actions` finds those.
GITHUB_BOT_NAMES = {"app/github-actions", "github-actions", "github-actions[bot]"}


def author_matcher(author: str | None) -> Callable[[dict], bool]:
    """True for items (issues, PRs) by this author; `app/github-actions` means the office's own logins."""
    if not author:
        return lambda item: True
    names = {author.removeprefix("app/")}
    if author in GITHUB_BOT_NAMES:
        names |= {n.strip() for n in os.environ.get("OFFICE_BOTS", "").split(",") if n.strip()}
    return lambda item: (item.get("user") or {}).get("login") in names


def label_names(values: Iterable[str] | None) -> list[str]:
    """--label a --label b,c -> [a, b, c]."""
    return [n.strip() for v in values or [] for n in v.split(",") if n.strip()]


def read_body(body: str | None, body_file: str | None) -> str | None:
    if body_file is None:
        return body
    if body_file == "-":
        return sys.stdin.read()
    try:
        with open(body_file, encoding="utf-8") as f:
            return f.read()
    except OSError as err:
        raise GhError(f"could not read {body_file}: {err.strerror}") from None


def compat(value: Any, key: str = "") -> Any:
    """GitHub's names on a Gitea answer, for `gh api`: UTC times, `locked`, and `state` on commit statuses."""
    if isinstance(value, list):
        return [compat(v) for v in value]
    if isinstance(value, dict):
        out = {k: compat(v, k) for k, v in value.items()}
        if "is_locked" in out and "locked" not in out:
            out["locked"] = out["is_locked"]
        if "context" in out and "status" in out and "state" not in out:
            out["state"] = out["status"]
        return out
    if key.endswith("_at") or key in ("created", "updated", "due_on"):
        return utc(value)
    return value
