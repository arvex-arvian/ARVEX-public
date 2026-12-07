"""The browser's small types: the error with its spoken line, the page protocol, a site and a page read (#893).

Moved out of `session.py` (#1736).
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import urlsplit

from .fields import Button, Field


class BrowserUnavailable(RuntimeError):
    """The browser can't be used right now. `line` is the one sentence ARVEX says."""

    def __init__(self, line: str) -> None:
        super().__init__(line)
        self.line = line


class PageLike(Protocol):
    """The part of Playwright's async Page the session uses, so tests can pass a fake."""

    url: str

    async def goto(self, url: str, **kwargs: Any) -> Any: ...

    async def evaluate(self, script: str) -> Any: ...

    def locator(self, selector: str) -> Any: ...

    async def screenshot(self, **kwargs: Any) -> bytes: ...

    def is_closed(self) -> bool: ...


@dataclass(frozen=True)
class BrowserSite:
    key: str
    name: str  # spoken
    home: str  # https only

    @property
    def base(self) -> str:
        return (urlsplit(self.home).hostname or "").removeprefix("www.")

    def owns(self, url: str) -> bool:
        """True for an https address on this site's host or one of its subdomains."""
        try:
            parts = urlsplit(url)
        except ValueError:
            return False
        host = parts.hostname or ""
        return parts.scheme == "https" and bool(self.base) and (host == self.base or host.endswith("." + self.base))


@dataclass
class PageState:
    text: str = ""
    fields: list[Field] = field(default_factory=list)
    buttons: list[Button] = field(default_factory=list)
    captcha: bool = False


Connect = Callable[[], Awaitable[tuple[Any, PageLike]]]


def _ref(ref: str) -> str:
    if not re.fullmatch(r"\d+", str(ref)):
        raise ValueError("bad element reference")
    return f'[data-arvex-ref="{ref}"]'
