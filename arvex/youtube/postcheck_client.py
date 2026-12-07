"""The post-upload check's YouTube client (#1101), moved out of `postcheck.py` (#1766).

Read only: `GoogleLiveVideos` uses the read-only sign-in and `_get` is its only call. The YouTube API can't pin a
comment or say whether one is pinned, so pinning stays Dilshan's job in Studio.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from ..vault.types import SecretStr
from .analytics import CALL_TIMEOUT, YouTubeError, YouTubeNotConnected, YouTubeUnreachable
from .comments import API, _reason, aiohttp_call
from .postcheck_model import LiveVideos

Call = Callable[[str, str, dict[str, str], dict | None, SecretStr], Awaitable[tuple[int, dict]]]


class GoogleLiveVideos:
    """`LiveVideos` over the YouTube Data API with the read-only sign-in. `_get` is the only call."""

    def __init__(self, token: Callable[[], Awaitable[SecretStr]], *, call: Call = aiohttp_call) -> None:
        self._token = token
        self._call = call

    async def _get(self, path: str, params: dict[str, str], *, empty_on: tuple[str, ...] = ()) -> dict:
        token = await self._token()
        try:
            status, data = await asyncio.wait_for(self._call("GET", API + path, params, None, token), CALL_TIMEOUT)
        except YouTubeError:
            raise
        except (asyncio.TimeoutError, OSError):
            raise YouTubeUnreachable("YouTube did not answer") from None
        except Exception:  # an HTTP library error: its text may hold the URL
            raise YouTubeUnreachable("YouTube call failed") from None
        if status == 401:
            raise YouTubeNotConnected("YouTube sign-in is not valid")
        if status == 403 and _reason(data) in empty_on:
            return {}
        if status == 403 and _reason(data) in ("insufficientPermissions", "ACCESS_TOKEN_SCOPE_INSUFFICIENT"):
            raise YouTubeNotConnected("YouTube sign-in lacks the read permission")
        if status != 200 or not isinstance(data, dict):
            raise YouTubeUnreachable("YouTube returned an error")
        return data

    async def video(self, video_id: str) -> dict | None:
        data = await self._get("videos", {"part": "snippet,status", "id": video_id})
        items = data.get("items") or []
        return items[0] if items and isinstance(items[0], dict) else None

    async def own_comments(self, video_id: str, channel_id: str) -> list[str]:
        data = await self._get("commentThreads", {"part": "snippet", "videoId": video_id, "maxResults": "100",
                                                  "order": "time", "textFormat": "plainText"},
                               empty_on=("commentsDisabled",))
        out = []
        for item in data.get("items") or []:
            inner = (((item or {}).get("snippet") or {}).get("topLevelComment") or {}).get("snippet") or {}
            if ((inner.get("authorChannelId") or {}).get("value")) == channel_id:
                out.append(str(inner.get("textOriginal") or inner.get("textDisplay") or ""))
        return out


def make_client() -> LiveVideos | None:
    """The real client, or None when the Google client id and secret aren't in .env."""
    from .signin import READONLY, client_from_env, token_source

    if client_from_env() is None:
        return None
    return GoogleLiveVideos(token_source((READONLY,)))


class FakeLiveVideos:
    """In-memory YouTube for tests. ``calls`` records ("GET", what, id) for each call; there is no write method.
    ``error`` makes every call raise it."""

    def __init__(self, videos: dict[str, dict] | None = None, comments: dict[str, list[str]] | None = None,
                 error: Exception | None = None) -> None:
        self.videos = dict(videos or {})
        self.comments = dict(comments or {})
        self.error = error
        self.calls: list[tuple[str, str, str]] = []

    async def video(self, video_id: str) -> dict | None:
        self.calls.append(("GET", "videos", video_id))
        if self.error:
            raise self.error
        return self.videos.get(video_id)

    async def own_comments(self, video_id: str, channel_id: str) -> list[str]:
        self.calls.append(("GET", "commentThreads", video_id))
        if self.error:
            raise self.error
        return list(self.comments.get(video_id, []))
