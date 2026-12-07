"""The post-upload check's names and shapes (#1101), moved out of `postcheck.py` (#1766).

`LiveVideos` has two GET methods and no write method, so the check can't post, pin, edit or delete anything.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Protocol

from . import slots

log = logging.getLogger("arvex.youtube.postcheck")  # the same logger name as before the split

FILE = "postcheck.json"
SIGN_IN_FILE = "postcheck-signin.json"  # in the Shorts folder: the day the "sign in again" push went
GRACE = timedelta(minutes=15)  # a Short is checked this long after its publish time, and may be this far off it
WINDOW = timedelta(hours=48)  # a failed or unreached Short is checked again for this long after it went public
SIGN_IN_AGAIN = "sign in again"
PUSH_MAX = 300
_TAG = re.compile(r"#\w+")

# id -> the short phrase for the day summary, the push and the spoken answer
PHRASES = {
    "plan": "no plan to compare", "video": "video not found", "title": "title changed", "visibility": "not public",
    "on_time": "wrong publish time", "ai_label": "no AI label", "hashtags": "hashtags missing",
    "description": "description changed", "affiliate": "affiliate text not approved",
    "question": "no question comment",
}


class LiveVideos(Protocol):
    """GET only: there is no method here that writes."""

    async def video(self, video_id: str) -> dict | None:
        """`videos.list part=snippet,status` for one video; None when YouTube has no such video."""
        ...

    async def own_comments(self, video_id: str, channel_id: str) -> list[str]:
        """The text of the channel's own top-level comments on the video."""
        ...


@dataclass(frozen=True)
class Planned:
    title: str
    description: str
    hashtags: tuple[str, ...]
    question: str | None
    publish_at: datetime  # aware


@dataclass(frozen=True)
class Item:
    id: str
    ok: bool
    note: str = ""


@dataclass(frozen=True)
class Result:
    folder: str
    channel: str | None
    title: str
    publish_at: datetime
    result: str  # "ok" | "failed" | "unreached"
    items: tuple[Item, ...]
    note: str = ""  # why YouTube wasn't reached in the last try (also on a `failed` kept from an earlier check)
    pushed: bool = False
    question: str | None = None  # the approved comment, for the push
    fresh: bool = False  # checked in this run, not read from the saved file

    @property
    def failed(self) -> list[Item]:
        return [i for i in self.items if not i.ok]

    @property
    def stale(self) -> bool:
        """YouTube wasn't reached for this Short, so this is not a fresh answer."""
        return self.result == "unreached" or bool(self.note)

    @property
    def name(self) -> str:
        return slots.CHANNEL_NAMES.get(self.channel or "", "A Short")


class PlanMissing(Exception):
    """There is nothing to compare the live video with."""


def _read_json(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _norm(text: str) -> str:
    return " ".join(text.split()).casefold()


def _when(value: object) -> datetime | None:
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo is not None else None
