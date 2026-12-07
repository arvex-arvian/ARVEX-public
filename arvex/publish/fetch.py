"""The GET-only page fetcher (#1102). `Fetcher` has one method and nothing that writes.

`AiohttpFetcher`: https only, no cookies, no Authorization header, an honest User-Agent, at most 5 redirects
(each hop checked again), no localhost, private or link-local address, a body of at most 2 MB, one total timeout.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urljoin, urlsplit

import aiohttp

MAX_BODY = 2_000_000
MAX_REDIRECTS = 5
PAGE_TIMEOUT = 8.0
LINK_TIMEOUT = 5.0
USER_AGENT = "ARVEX-publish-check/1.0 (owner's own listings; one GET a week)"
_REDIRECTS = (301, 302, 303, 307, 308)


class Unreachable(Exception):
    """The page could not be fetched (offline, timeout, refused address). `note` is safe to show."""

    def __init__(self, note: str) -> None:
        super().__init__(note)
        self.note = note


@dataclass(frozen=True)
class Page:
    status: int
    final_url: str
    text: str  # body capped at MAX_BODY


class Fetcher(Protocol):
    async def get(self, url: str, timeout: float = PAGE_TIMEOUT) -> Page:
        """One HTTP GET. Raises Unreachable."""
        ...


def _public_ip(text: str) -> bool:
    try:
        ip = ipaddress.ip_address(text.split("%")[0])
    except ValueError:
        return False
    return ip.is_global and not ip.is_multicast


async def _check_host(url: str) -> None:
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme != "https" or not host or host.lower() == "localhost":
        raise Unreachable("refused: not a public https address")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        if not _public_ip(host):
            raise Unreachable("refused: not a public address")
        return
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, parts.port or 443, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise Unreachable("couldn't look the address up") from None
    if not infos or not all(_public_ip(str(i[4][0])) for i in infos):
        raise Unreachable("refused: not a public address")


class AiohttpFetcher:
    """GET with aiohttp. Nothing else on `aiohttp.ClientSession` is called."""

    async def get(self, url: str, timeout: float = PAGE_TIMEOUT) -> Page:
        try:
            return await asyncio.wait_for(self._get(url), timeout)
        except asyncio.TimeoutError:
            raise Unreachable("timed out") from None
        except aiohttp.ClientError:
            raise Unreachable("couldn't connect") from None

    async def _get(self, url: str) -> Page:
        async with aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar(),
                                         headers={"User-Agent": USER_AGENT}) as session:
            for _ in range(MAX_REDIRECTS + 1):
                await _check_host(url)
                async with session.get(url, allow_redirects=False) as response:
                    if response.status in _REDIRECTS and response.headers.get("Location"):
                        url = urljoin(url, response.headers["Location"])
                        continue
                    body = bytearray()
                    async for chunk in response.content.iter_chunked(65536):
                        body += chunk
                        if len(body) >= MAX_BODY:
                            break
                    return Page(response.status, url, bytes(body[:MAX_BODY]).decode("utf-8", "replace"))
            raise Unreachable("too many redirects")


class FakeFetcher:
    """Tests: answers from a dict of url -> Page (or an exception), and records every call."""

    def __init__(self, pages: dict[str, Page | Exception] | None = None) -> None:
        self.pages = pages or {}
        self.calls: list[tuple[str, str]] = []  # ("GET", url): the only method there is

    async def get(self, url: str, timeout: float = PAGE_TIMEOUT) -> Page:
        self.calls.append(("GET", url))
        answer = self.pages.get(url, Page(404, url, ""))
        if isinstance(answer, Exception):
            raise answer
        return answer
