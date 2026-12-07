"""What every autopilot job adapter shares (#974): the failure guard, the skill lookup and the data paths.

Moved out of `jobs.py` (#1735); `from arvex.autopilot.jobs import JobFailed` still works.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from ..config import DEFAULT_DB_PATH
from ..publish import fetch as publish_fetch
from ..publish import runsheet as publish_runsheet
from ..youtube import postcheck
from . import niche, platforms
from .routine import NotBuiltYet

log = logging.getLogger(__name__)


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


class JobFailed(Exception):
    """An autopilot job failed. It carries only the error's type name: `arvex/jobs.py` logs a failed job with
    its traceback and message, and a mail or Gumroad error could hold buyer text or the token."""


async def _guard(key: str, work: Callable[[], Awaitable[str]]) -> str:
    try:
        return await work()
    except (NotBuiltYet, asyncio.CancelledError):
        raise
    except Exception as exc:
        log.warning("Autopilot: %s failed (%s)", key, type(exc).__name__)
        raise JobFailed(type(exc).__name__) from None


class AdapterBase:
    """The adapters' shared state and lookups; `jobs.Adapters` adds the jobs themselves."""

    def __init__(self, context: Callable[[], Any], platform_setting: str = "") -> None:
        self.context = context
        self.platform_setting = platform_setting  # ARVEX_PLATFORM_CHECKS, read by the autopilot skill
        self.live_videos: postcheck.LiveVideos | None = None  # tests: a fake YouTube
        self.publish_fetcher: publish_fetch.Fetcher | None = None  # tests: a fake page fetcher
        self.publish_root = publish_runsheet.ROOT

    def _ctx(self) -> Any:
        ctx = self.context()
        if ctx is None or getattr(ctx, "assistant", None) is None:
            raise NotBuiltYet("ARVEX is still starting")
        return ctx

    @staticmethod
    def _skill(ctx: Any, name: str, what: str) -> Any:
        found = next((s for s in getattr(ctx.assistant, "skills", None) or [] if s.name == name), None)
        if found is None:
            raise NotBuiltYet(f"{what} is off")
        return found


def niche_folder(ctx: Any) -> Path:
    """`data/autopilot/niche-scans`, next to ARVEX's database."""
    db = getattr(getattr(ctx, "settings", None), "db_path", None) or DEFAULT_DB_PATH
    return Path(db).parent / niche.FOLDER


def platform_file(ctx: Any) -> Path:
    """`data/autopilot/platforms.json`, next to ARVEX's database."""
    db = getattr(getattr(ctx, "settings", None), "db_path", None) or DEFAULT_DB_PATH
    return Path(db).parent / platforms.FILE
