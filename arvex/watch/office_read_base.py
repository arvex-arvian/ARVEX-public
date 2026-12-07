"""What every office read shares: the GET-only Gitea client and the small parsing helpers (#1634)."""

from __future__ import annotations

import re
from collections.abc import Awaitable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

from .gitea import GiteaError

PAGE = 50  # Gitea's page size: the newest 50 of each list is plenty for the office
APPROVED_LABEL = "ready-to-merge"
_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")  # a runner label: ubuntu-latest, macos-latest, office-fast
GITEA_DB_TIMEOUT = 5.0  # seconds to wait on a locked database


class GiteaLike(Protocol):
    async def call(self, method: str, path: str, params: dict[str, Any] | None = None,
                   body: Any = None) -> Any: ...


class ReadOnlyGitea:
    """A Gitea client that only ever sends GET: anything else raises before a request is made."""

    def __init__(self, gitea: GiteaLike) -> None:
        self._gitea = gitea

    async def call(self, method: str, path: str, params: dict[str, Any] | None = None, body: Any = None) -> Any:
        if method != "GET" or body is not None:
            raise ValueError("The office alerts only read Gitea")
        return await self._gitea.call("GET", path, params)

    async def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        return await self.call("GET", path, params)


def _time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo is not None else None


def _number(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _dicts(answer: Any, key: str | None = None) -> list[dict] | None:
    items = answer.get(key) if key is not None and isinstance(answer, dict) else answer
    if not isinstance(items, list):
        return None
    return [i for i in items if isinstance(i, dict)]


def file_mtime(path: Path | None) -> datetime | None:
    """When the file last changed, or None if no path is set or it can't be read."""
    if path is None:
        return None
    try:
        return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
    except (OSError, OverflowError, ValueError):
        return None


def _labels(item: dict) -> set[str]:
    return {lab.get("name") for lab in item.get("labels") or [] if isinstance(lab, dict)}


def _labels_of(value: Any) -> frozenset[str]:
    """Runner labels, or none when any of them isn't a plain label: such a list can't be judged."""
    if not isinstance(value, list) or not all(isinstance(v, str) and _LABEL.fullmatch(v) for v in value):
        return frozenset()
    return frozenset(value)


async def _quiet(call: Awaitable[Any]) -> Any:
    try:
        return await call
    except GiteaError:
        return None  # 403, 404 or unreachable: this part is unknown


def _seen(value: Any) -> datetime | None:
    if not _number(value):
        return None  # 0 or empty: it has never checked in
    try:
        return datetime.fromtimestamp(value, tz=timezone.utc)
    except (OSError, OverflowError, ValueError):
        return None
