"""The YouTube access token, from the sign-in of #840 ("connect YouTube").

One place for every YouTube caller: the weekly numbers (#848) and the comment replies (#849). Each caller names
the scopes it needs, so a grant made before the reply scope existed still reads the numbers, and replying says
"sign in again". Errors become the YouTube errors the skills already speak; the token is never logged.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from ..config import _env_str
from ..google_oauth import (
    ClientRejected,
    GoogleClient,
    GoogleUnreachable,
    OAuthError,
    SignInExpired,
    TokenStore,
    access_token,
    aiohttp_post,
    forget_access_token,
)
from ..vault.types import SecretStr
from .analytics import YouTubeNotConnected, YouTubeUnreachable

PRODUCT = "youtube"
READONLY = "https://www.googleapis.com/auth/youtube.readonly"
ANALYTICS = "https://www.googleapis.com/auth/yt-analytics.readonly"
FORCE_SSL = "https://www.googleapis.com/auth/youtube.force-ssl"  # read and post comments
UPLOAD = "https://www.googleapis.com/auth/youtube.upload"  # approved Shorts only, always private (youtube/upload.py)
STATS_SCOPES = (READONLY, ANALYTICS)
COMMENT_SCOPES = (FORCE_SSL,)
ALL_SCOPES = (READONLY, ANALYTICS, FORCE_SSL, UPLOAD)  # what "connect YouTube" asks for

TokenSource = Callable[[], Awaitable[SecretStr]]


def client_from_env() -> GoogleClient | None:
    client_id = _env_str("GOOGLE_CLIENT_ID", "").strip()
    secret = _env_str("GOOGLE_CLIENT_SECRET", "").strip()
    return GoogleClient(client_id, SecretStr(secret)) if client_id and secret else None


def _keyring() -> TokenStore:
    from ..google_oauth import KeyringTokenStore

    return KeyringTokenStore()


def token_source(scopes: tuple[str, ...], *, client: Callable[[], GoogleClient | None] = client_from_env,
                 store: Callable[[], TokenStore] = _keyring, post=None) -> TokenSource:
    """An async function that returns a fresh access token holding `scopes`, or raises a YouTube error."""

    async def token() -> SecretStr:
        google = client()
        if google is None:
            raise YouTubeNotConnected("YouTube is not set up")
        try:
            grant = await asyncio.to_thread(store().load, PRODUCT)
        except OAuthError:
            raise YouTubeNotConnected("the sign-in store is not readable") from None
        if grant is None or not set(scopes) <= set(grant.scopes):
            raise YouTubeNotConnected("YouTube is not connected with this permission")
        try:
            return await access_token(google, grant, post=post or aiohttp_post())
        except GoogleUnreachable:
            raise YouTubeUnreachable("Google did not answer") from None
        except (SignInExpired, ClientRejected):
            forget_access_token(grant)
            raise YouTubeNotConnected("the YouTube sign-in is not valid") from None
        except OAuthError:
            raise YouTubeNotConnected("the YouTube sign-in failed") from None

    return token
