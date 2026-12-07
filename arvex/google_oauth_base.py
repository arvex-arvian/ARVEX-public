"""Google sign-in's addresses, time limits, errors and value types, and its plain HTTP calls.
Moved out of `google_oauth.py` (#1730); token values are still never logged or put in an error."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from .vault.types import SecretStr

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"

SIGN_IN_TIMEOUT = 120.0  # seconds Dilshan has to click Allow
EXCHANGE_TIMEOUT = 10.0  # code for tokens
REFRESH_TIMEOUT = 5.0
REVOKE_TIMEOUT = 5.0
REQUEST_READ_TIMEOUT = 5.0  # a connection that says nothing is dropped after this
MAX_REQUEST_BYTES = 8192
EXPIRY_MARGIN = 60.0  # a cached access token is renewed this long before it runs out

Post = Callable[[str, dict[str, str]], Awaitable[tuple[int, dict]]]


class OAuthError(Exception):
    """Base error. Its message is a fixed sentence: never a URL, code or token."""


class NotSignedIn(OAuthError):
    """No grant is stored."""


class SignInExpired(OAuthError):
    """Google no longer accepts the stored grant (invalid_grant)."""


class GoogleUnreachable(OAuthError):
    """Network trouble or a timeout talking to Google."""


class SignInFailed(OAuthError):
    """Denied, wrong state, a bad redirect, missing scopes, or no click in time."""


class ClientRejected(OAuthError):
    """Google doesn't accept the client id or secret."""


class StoreError(OAuthError):
    """Credential Manager could not be used."""


@dataclass(frozen=True)
class GoogleClient:
    client_id: str
    client_secret: SecretStr


@dataclass(frozen=True)
class Grant:
    refresh_token: SecretStr
    scopes: tuple[str, ...]


def aiohttp_post(timeout: float = EXCHANGE_TIMEOUT) -> Post:
    """The real `post`: a form POST to Google. Network trouble becomes GoogleUnreachable with no details."""

    async def post(url: str, data: dict[str, str]) -> tuple[int, dict]:
        import aiohttp

        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as session:
                async with session.post(url, data=data) as response:
                    try:
                        body = await response.json(content_type=None)
                    except (ValueError, aiohttp.ClientError):
                        body = {}
                    return response.status, body if isinstance(body, dict) else {}
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
            raise GoogleUnreachable("Google didn't answer.") from None

    return post


async def revoke(token: SecretStr, *, post: Post) -> bool:
    """Ask Google to forget the grant. False when it didn't confirm (offline, timeout, refused)."""
    try:
        status, _ = await asyncio.wait_for(post(REVOKE_URL, {"token": token.get_secret_value()}), REVOKE_TIMEOUT)
    except (OAuthError, asyncio.TimeoutError):
        return False
    return status == 200


async def _post(post: Post, url: str, data: dict[str, str], timeout: float) -> tuple[int, dict]:
    try:
        return await asyncio.wait_for(post(url, data), timeout)
    except asyncio.TimeoutError:
        raise GoogleUnreachable("Google didn't answer.") from None


def _raise_for(status: int, body: dict) -> None:
    error = body.get("error")
    if status >= 500 or status == 429:
        raise GoogleUnreachable("Google is not answering properly.")
    if error == "invalid_grant":
        raise SignInExpired("Google no longer accepts this sign-in.")
    if error in ("invalid_client", "unauthorized_client"):
        raise ClientRejected("Google does not accept the client id or secret.")
    raise SignInFailed("Google refused the sign-in.")
