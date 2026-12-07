"""A YouTube comment, the client interface and the fake for tests (#849), moved out of `comments.py` (#1768).

`comments.py` imports every name back, so `from arvex.youtube.comments import X` keeps working.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Protocol

from .analytics import YouTubeError

MAX_BATCH = 20
FETCH = 50  # comment threads read per check; answered ones and our own are dropped
API = "https://www.googleapis.com/youtube/v3/"


@dataclass(frozen=True)
class YouTubeComment:
    id: str  # top-level comment id, which is the parent of our reply
    video_id: str
    video_title: str
    author: str
    text: str  # plain text (textOriginal)
    published: dt.datetime
    author_id: str = ""  # the viewer's channel id, when YouTube gives it: one GUIDE reply per viewer (#1123)

    @property
    def viewer(self) -> str:
        """Who wrote it: the channel id, else the display name."""
        return self.author_id or f"name:{self.author}"


class YouTubeComments(Protocol):
    async def list_new(self, limit: int = MAX_BATCH) -> list[YouTubeComment]: ...

    async def post_reply(self, parent_id: str, text: str) -> str:
        """Post a reply and return its id. Raises YouTubeError."""
        ...


class FakeYouTube:
    """In-memory comments for tests, like FakeMail. ``posted`` records (parent_id, text).

    ``error`` makes every call fail; ``fail_ids`` makes posting to those parents fail.
    """

    def __init__(self, comments: list[YouTubeComment] | None = None, error: Exception | None = None,
                 fail_ids: set[str] | None = None) -> None:
        self.comments = list(comments or [])
        self.error = error
        self.fail_ids = set(fail_ids or ())
        self.calls: list[str] = []
        self.posted: list[tuple[str, str]] = []

    async def list_new(self, limit: int = MAX_BATCH) -> list[YouTubeComment]:
        self.calls.append("list_new")
        if self.error:
            raise self.error
        return self.comments[:limit]

    async def post_reply(self, parent_id: str, text: str) -> str:
        self.calls.append("post_reply")
        if self.error:
            raise self.error
        if parent_id in self.fail_ids:
            raise YouTubeError("post failed")
        self.posted.append((parent_id, text))
        return f"reply{len(self.posted)}"
