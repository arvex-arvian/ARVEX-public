"""Public page -> what the page says (#1102). One parser per platform, stdlib `html.parser`, no network.

Gumroad is parsed from its public product page (Open Graph meta tags, `product:price:amount`, the visible text).
Fiverr and Upwork are never fetched: their terms bar automated access and they sit behind bot walls, so they
return `HandCheck` and Dilshan checks them by hand. A page that asks for a captcha or answers 403/429/503 is
`Blocked`, which the check reports as unreached, never as OK.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from urllib.parse import urlsplit

from .fetch import Page

HOSTS = {"gumroad": ("gumroad.com",), "fiverr": ("fiverr.com",), "upwork": ("upwork.com",)}
FETCHED = frozenset({"gumroad"})  # platforms whose public page the check may GET
# What each platform's public page shows, so what a runsheet may plan (and the check can compare).
CHECKABLE: dict[str, frozenset[str]] = {
    "gumroad": frozenset({"title", "price", "description", "images", "ai_disclosure", "extras", "links"}),
    "fiverr": frozenset(),
    "upwork": frozenset(),
}
_BLOCKED = (403, 429, 503)
_CHALLENGE = ("captcha", "just a moment", "verify you are human", "access denied", "unusual traffic")
_GONE = ("page not found", "this product is not available", "this product has been unpublished",
         "product not found")


@dataclass(frozen=True)
class Live:
    public: bool
    title: str = ""
    price: Decimal | None = None
    description: str = ""
    tags: tuple[str, ...] = ()
    images: int = 0
    text: str = ""  # visible page text


@dataclass(frozen=True)
class Blocked:
    note: str


@dataclass(frozen=True)
class HandCheck:
    note: str = "check by hand"


def norm(text: str) -> str:
    return " ".join(text.split()).casefold()


def host_ok(platform: str, url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in HOSTS.get(platform, ()))


class _Scan(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, list[str]] = {}
        self.images: set[str] = set()
        self.title = ""
        self.text: list[str] = []
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: (v or "") for k, v in attrs}
        if tag == "meta" and a.get("content"):
            key = a.get("property") or a.get("name")
            if key:
                self.meta.setdefault(key.lower(), []).append(a["content"])
        elif tag == "img" and a.get("src", "").startswith(("https://", "http://")):
            self.images.add(a["src"])
        elif tag in ("script", "style", "noscript"):
            self._skip += 1
        elif tag == "title":
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "noscript") and self._skip:
            self._skip -= 1
        elif tag == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.text.append(data)


def _first(scan: _Scan, *keys: str) -> str:
    for key in keys:
        if scan.meta.get(key):
            return scan.meta[key][0].strip()
    return ""


def parse_gumroad(page: Page) -> Live | Blocked:
    body = page.text.lower()
    if page.status in _BLOCKED or (page.status != 200 and any(m in body for m in _CHALLENGE)):
        return Blocked(f"blocked or captcha (HTTP {page.status})")
    if page.status in (404, 410):
        return Live(public=False)
    if page.status != 200:
        return Blocked(f"unexpected HTTP {page.status}")
    scan = _Scan()
    scan.feed(page.text)
    scan.close()
    text = " ".join(" ".join(scan.text).split())
    if any(m in body for m in _CHALLENGE[:3]) and not scan.meta.get("og:title"):
        return Blocked("captcha")  # a challenge page has no product meta tags
    title = _first(scan, "og:title", "twitter:title") or " ".join(scan.title.split())
    gone = any(m in norm(text)[:400] for m in _GONE) and not scan.meta.get("product:price:amount")
    if not title or gone:
        return Live(public=False, text=text)
    price = None
    try:
        raw = _first(scan, "product:price:amount")
        price = Decimal(raw) if raw else None
    except InvalidOperation:
        price = None
    images = set(scan.images) | set(scan.meta.get("og:image", []))
    return Live(True, title, price, _first(scan, "og:description", "description"), (), len(images), text)


def parse(platform: str, page: Page) -> Live | Blocked | HandCheck:
    if platform == "gumroad":
        return parse_gumroad(page)
    return HandCheck()
