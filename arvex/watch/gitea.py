"""A small client for our own Gitea server (the office's code home since 28 Oct 2026), for voice commands.

Only the server Dilshan set (ARVEX_GITEA_URL, by default http://127.0.0.1:3000) and only the repo in
ARVEX_GITEA_REPO. The token (ARVEX_GITEA_TOKEN, in .env) goes in the Authorization header of each request and
nowhere else: not in a log line, not in an error, not in repr(). Redirects are never followed, so the token can't
be sent to another host. Every call has a timeout.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse

import aiohttp

log = logging.getLogger(__name__)

DEFAULT_URL = "http://127.0.0.1:3000"
DEFAULT_REPO = "arvex/ARVEX"
CALL_TIMEOUT = 4.0


class GiteaError(Exception):
    """A Gitea call failed. `status` is the HTTP status, or None for a network error or timeout."""

    def __init__(self, status: int | None = None) -> None:
        super().__init__(f"Gitea error {status}" if status else "Gitea unreachable")
        self.status = status


def safe_url(url: str) -> bool:
    """Only http(s) with a host; plain http only for this PC or its Tailscale name (never the internet)."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    local = parsed.hostname in ("127.0.0.1", "localhost", "::1") or parsed.hostname.endswith(".ts.net")
    return parsed.scheme == "https" or local


class GiteaClient:
    def __init__(self, url: str, token: str, repo: str,
                 session_factory: Callable[[], aiohttp.ClientSession] | None = None,
                 timeout: float = CALL_TIMEOUT) -> None:
        if not safe_url(url):
            raise ValueError("ARVEX_GITEA_URL must be https, or http on this PC")
        self.base = url.rstrip("/") + f"/api/v1/repos/{repo}"
        self.repo = repo
        self.timeout = timeout
        self._token = token
        self._session_factory = session_factory or aiohttp.ClientSession
        self._session: aiohttp.ClientSession | None = None

    def __repr__(self) -> str:
        return f"GiteaClient(repo={self.repo!r})"

    def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = self._session_factory()
        return self._session

    async def call(self, method: str, path: str, params: dict[str, Any] | None = None,
                   body: Any = None) -> Any:
        """The JSON answer to `method` on the repo API + `path`, or GiteaError. Never follows a redirect."""
        if not path.startswith("/"):
            raise ValueError("A Gitea path starts with /")
        headers = {"Authorization": f"token {self._token}", "Accept": "application/json", "User-Agent": "ARVEX"}
        try:
            async with self._get_session().request(method, self.base + path, params=params, json=body,
                                                   headers=headers, allow_redirects=False,
                                                   timeout=aiohttp.ClientTimeout(total=self.timeout)) as resp:
                if resp.status >= 300:
                    raise GiteaError(resp.status)
                return await resp.json() if resp.status != 204 else None
        except GiteaError as exc:
            log.debug("Gitea call failed with status %s", exc.status)
            raise
        except asyncio.CancelledError:
            raise
        except (aiohttp.ClientError, TimeoutError, asyncio.TimeoutError, ValueError) as exc:  # two classes on 3.10
            log.debug("Gitea call failed (%s)", type(exc).__name__)
            raise GiteaError(None) from None

    async def close(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()
