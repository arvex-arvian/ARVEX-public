"""The real YouTube comments client (#849), moved out of `comments.py` (#1768).

It uses the sign-in of #840 with the `youtube.force-ssl` scope. The only host called is
`www.googleapis.com/youtube/v3/`, and the token is sent only as an `Authorization` header. `comments.py` imports
every name back, so `from arvex.youtube.comments import X` keeps working.
"""

from __future__ import annotations

import asyncio
import datetime as dt
from collections.abc import Awaitable, Callable

from ..vault.types import SecretStr
from .analytics import CALL_TIMEOUT, YouTubeError, YouTubeNotConnected, YouTubeUnreachable
from .comments_types import API, FETCH, MAX_BATCH, YouTubeComment, YouTubeComments

Call = Callable[[str, str, dict[str, str], dict | None, SecretStr], Awaitable[tuple[int, dict]]]


class GoogleComments:
    """Unanswered top-level comments on the channel, and posting one reply. `call` is aiohttp in production."""

    def __init__(self, token: Callable[[], Awaitable[SecretStr]], *, call: Call) -> None:
        self._token = token
        self._call_fn = call
        self._channel: str | None = None

    async def _call(self, method: str, path: str, params: dict[str, str], body: dict | None = None) -> dict:
        token = await self._token()
        try:
            status, data = await asyncio.wait_for(self._call_fn(method, API + path, params, body, token),
                                                  CALL_TIMEOUT)
        except YouTubeError:
            raise
        except (asyncio.TimeoutError, OSError):
            raise YouTubeUnreachable("YouTube did not answer") from None
        except Exception:  # an HTTP library error: its text may hold the URL
            raise YouTubeUnreachable("YouTube call failed") from None
        if status == 401:
            raise YouTubeNotConnected("YouTube sign-in is not valid")
        if status == 403 and _reason(data) in ("insufficientPermissions", "ACCESS_TOKEN_SCOPE_INSUFFICIENT"):
            raise YouTubeNotConnected("YouTube sign-in lacks the reply permission")
        if status != 200 or not isinstance(data, dict):
            raise YouTubeUnreachable("YouTube returned an error")
        return data

    async def _channel_id(self) -> str:
        if self._channel is None:
            items = (await self._call("GET", "channels", {"part": "id", "mine": "true"})).get("items") or []
            channel = str((items[0] if items else {}).get("id") or "")
            if not channel:
                raise YouTubeNotConnected("no channel on this account")
            self._channel = channel
        return self._channel

    async def list_new(self, limit: int = MAX_BATCH) -> list[YouTubeComment]:
        channel = await self._channel_id()
        data = await self._call("GET", "commentThreads", {
            "part": "snippet", "allThreadsRelatedToChannelId": channel, "order": "time",
            "maxResults": str(FETCH), "textFormat": "plainText"})
        found: list[tuple[str, dict]] = []
        for item in data.get("items") or []:
            snippet = (item or {}).get("snippet") or {}
            top = (snippet.get("topLevelComment") or {})
            inner = top.get("snippet") or {}
            author = ((inner.get("authorChannelId") or {}).get("value")) or ""
            if snippet.get("totalReplyCount") or author == channel or not top.get("id"):
                continue  # already answered, or our own comment
            found.append((str(top["id"]), inner))
        titles = await self._titles({str(inner.get("videoId") or "") for _, inner in found} - {""})
        out = []
        for comment_id, inner in found[:limit]:
            video = str(inner.get("videoId") or "")
            out.append(YouTubeComment(
                comment_id, video, titles.get(video, ""), str(inner.get("authorDisplayName") or "").lstrip("@"),
                str(inner.get("textOriginal") or inner.get("textDisplay") or ""), _when(inner.get("publishedAt")),
                str((inner.get("authorChannelId") or {}).get("value") or "")))
        return out

    async def _titles(self, ids: set[str]) -> dict[str, str]:
        if not ids:
            return {}
        data = await self._call("GET", "videos", {"part": "snippet", "id": ",".join(sorted(ids)[:FETCH])})
        return {str(item.get("id")): str((item.get("snippet") or {}).get("title") or "")
                for item in data.get("items") or []}

    async def post_reply(self, parent_id: str, text: str) -> str:
        data = await self._call("POST", "comments", {"part": "snippet"},
                                {"snippet": {"parentId": parent_id, "textOriginal": text}})
        reply_id = data.get("id")
        if not isinstance(reply_id, str) or not reply_id:
            raise YouTubeUnreachable("YouTube did not confirm the reply")
        return reply_id


def _reason(data: object) -> str:
    try:
        errors = data["error"].get("errors") or [{}]  # type: ignore[index]
        return str(errors[0].get("reason") or data["error"].get("status") or "")  # type: ignore[index]
    except (KeyError, TypeError, AttributeError, IndexError):
        return ""


def _when(value: object) -> dt.datetime:
    try:
        return dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return dt.datetime.now(dt.timezone.utc)


async def aiohttp_call(method: str, url: str, params: dict[str, str], body: dict | None,
                       token: SecretStr) -> tuple[int, dict]:
    """The production `Call`: the token in the Authorization header only, JSON in and out."""
    import aiohttp

    if not url.startswith(API):
        raise YouTubeError("blocked host")
    headers = {"Authorization": f"Bearer {token.get_secret_value()}"}
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=CALL_TIMEOUT)) as session:
        async with session.request(method, url, params=params, json=body, headers=headers) as resp:
            try:
                return resp.status, await resp.json(content_type=None)
            except ValueError:
                return resp.status, {}


def make_client(settings: object = None) -> YouTubeComments | None:
    """The real client. None when the Google client id and secret aren't in .env (setup guide step 7)."""
    from .signin import COMMENT_SCOPES, client_from_env, token_source

    if client_from_env() is None:
        return None
    return GoogleComments(token_source(COMMENT_SCOPES), call=aiohttp_call)
