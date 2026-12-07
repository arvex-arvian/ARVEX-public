"""Sign in to Google from the PC, keep the grant in Credential Manager, and trade it for short-lived tokens.

Shared by the YouTube skill now and Gmail later; nothing here speaks or listens. The flow is Google's
installed-app flow: a loopback redirect on 127.0.0.1 (random port, one request) with PKCE and a `state`
check. Tokens never go in a log, a file, an error message or a tool result: errors carry only a fixed
sentence, and the values are wrapped in `SecretStr` and taught to the redactor.

Split into `google_oauth_base.py`, `google_oauth_store.py` and `google_oauth_page.py` (#1730); every name that
moved is imported back here, so `from arvex.google_oauth import X` keeps working.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import secrets
import time
import webbrowser
from collections.abc import Callable
from urllib.parse import urlencode

from .google_oauth_base import (  # noqa: F401
    AUTH_URL,
    EXCHANGE_TIMEOUT,
    EXPIRY_MARGIN,
    MAX_REQUEST_BYTES,
    REFRESH_TIMEOUT,
    REQUEST_READ_TIMEOUT,
    REVOKE_TIMEOUT,
    REVOKE_URL,
    SIGN_IN_TIMEOUT,
    TOKEN_URL,
    ClientRejected,
    GoogleClient,
    GoogleUnreachable,
    Grant,
    NotSignedIn,
    OAuthError,
    Post,
    SignInExpired,
    SignInFailed,
    StoreError,
    _post,
    _raise_for,
    aiohttp_post,
    revoke,
)
from .google_oauth_page import _PAGE, _challenge, _redirect_params, _respond  # noqa: F401
from .google_oauth_store import (  # noqa: F401
    KEYRING_ACCOUNT,
    KEYRING_PREFIX,
    KeyringTokenStore,
    MemoryTokenStore,
    TokenStore,
)
from .vault.redact import REDACTOR
from .vault.types import SecretStr

log = logging.getLogger(__name__)


# --- access tokens ------------------------------------------------------------------------------
_access_cache: dict[str, tuple[SecretStr, float]] = {}  # refresh token -> (access token, monotonic expiry)


def forget_access_token(grant: Grant) -> None:
    _access_cache.pop(grant.refresh_token.get_secret_value(), None)


async def access_token(client: GoogleClient, grant: Grant, *, post: Post,
                       clock: Callable[[], float] = time.monotonic) -> SecretStr:
    """A usable access token, from memory when it still has a minute left, otherwise refreshed."""
    key = grant.refresh_token.get_secret_value()
    cached = _access_cache.get(key)
    if cached is not None and clock() < cached[1] - EXPIRY_MARGIN:
        return cached[0]
    status, body = await _post(post, TOKEN_URL, {
        "grant_type": "refresh_token",
        "refresh_token": key,
        "client_id": client.client_id,
        "client_secret": client.client_secret.get_secret_value(),
    }, REFRESH_TIMEOUT)
    token = body.get("access_token") if status == 200 else None
    if not isinstance(token, str) or not token:
        _raise_for(status, body)
    expires_in = body.get("expires_in")
    lifetime = float(expires_in) if isinstance(expires_in, (int, float)) else 3600.0
    REDACTOR.learn(token)
    secret = SecretStr(token)
    _access_cache[key] = (secret, clock() + lifetime)
    return secret


# --- sign in ------------------------------------------------------------------------------------
async def sign_in(client: GoogleClient, scopes: tuple[str, ...] | list[str], *, post: Post,
                  open_browser: Callable[[str], bool] = webbrowser.open, timeout: float = SIGN_IN_TIMEOUT,
                  opened: asyncio.Future[bool] | None = None) -> Grant:
    """Open Google's page once and wait for the redirect. `opened` gets whether the browser could be opened.

    Raises SignInFailed (denied, wrong state, a stray request, no click within `timeout`), ClientRejected,
    GoogleUnreachable. When the browser can't be opened the URL is printed to the console; it holds no secret.
    """
    scopes = tuple(scopes)
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    outcome: asyncio.Future[dict[str, str] | None] = asyncio.get_running_loop().create_future()
    seen_request = False
    port = 0

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        nonlocal seen_request
        try:
            try:
                head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), REQUEST_READ_TIMEOUT)
            except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError, OSError):
                return  # a browser's idle pre-connection: not a request
            if seen_request or len(head) > MAX_REQUEST_BYTES:
                await _respond(writer, "404 Not Found", b"Nothing here.")
                return
            seen_request = True
            params = _redirect_params(head, port)
            if params is None:
                await _respond(writer, "400 Bad Request", b"That did not look like Google's answer. Try again.")
                if not outcome.done():
                    outcome.set_result(None)
                return
            await _respond(writer, "200 OK", b"You can close this tab and go back to ARVEX.")
            if not outcome.done():
                outcome.set_result(params)
        finally:
            with contextlib.suppress(OSError):
                writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0, limit=MAX_REQUEST_BYTES)
    try:
        port = server.sockets[0].getsockname()[1]
        redirect = f"http://127.0.0.1:{port}/"
        url = AUTH_URL + "?" + urlencode({
            "client_id": client.client_id,
            "redirect_uri": redirect,
            "response_type": "code",
            "scope": " ".join(scopes),
            "state": state,
            "code_challenge": _challenge(verifier),
            "code_challenge_method": "S256",
            "access_type": "offline",
            "prompt": "consent",
        })
        try:
            ok = bool(await asyncio.to_thread(open_browser, url))
        except Exception:  # a broken default browser must not end the sign-in
            ok = False
        if not ok:
            print("Open this link to sign in to Google:\n" + url, flush=True)
        if opened is not None and not opened.done():
            opened.set_result(ok)
        try:
            params = await asyncio.wait_for(outcome, timeout)
        except asyncio.TimeoutError:
            raise SignInFailed("The sign-in timed out.") from None
    finally:
        if opened is not None and not opened.done():
            opened.set_result(False)
        server.close()
        with contextlib.suppress(asyncio.TimeoutError, OSError):
            await asyncio.wait_for(server.wait_closed(), 2.0)

    if params is None or not secrets.compare_digest(params.get("state", ""), state):
        raise SignInFailed("The sign-in answer did not match.")
    if "error" in params or not params.get("code"):
        raise SignInFailed("The sign-in was not allowed.")
    status, body = await _post(post, TOKEN_URL, {
        "grant_type": "authorization_code",
        "code": params["code"],
        "code_verifier": verifier,
        "redirect_uri": redirect,
        "client_id": client.client_id,
        "client_secret": client.client_secret.get_secret_value(),
    }, EXCHANGE_TIMEOUT)
    refresh = body.get("refresh_token") if status == 200 else None
    if not isinstance(refresh, str) or not refresh:
        if status == 200:
            raise SignInFailed("Google gave no long-lived sign-in.")
        _raise_for(status, body)
    REDACTOR.learn(refresh)
    granted = body.get("scope")
    got = tuple(granted.split()) if isinstance(granted, str) and granted else scopes
    if not set(scopes) <= set(got):
        raise SignInFailed("Not every permission was allowed.")
    return Grant(SecretStr(refresh), got)
