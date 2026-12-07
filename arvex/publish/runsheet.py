"""The runsheet: what was approved for one published item (#1102). Pure: no network.

One JSON file per item, `data/publish/<platform>/<item-id>.json`:

    {"id": "excel-budget", "platform": "gumroad", "url": "https://x.gumroad.com/l/budget",
     "title": "...", "price": "9.00", "currency": "USD", "description": "...", "tags": ["excel"],
     "links": ["https://example.com/guide"], "images": 3, "ai_disclosure": "Made with AI help",
     "extras": {"pinned comment": "..."}, "planned": ["title", "price", "description"],
     "published_at": "2026-11-12T09:00:00+11:00"}

`planned` lists the fields the check must find on the live page. A planned field that is empty or unreadable
is a failed "runsheet" item, never a pass. `url` is https with no query string (a query can carry a token).
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit

from ..config import PROJECT_ROOT

ROOT = PROJECT_ROOT / "data" / "publish"
PLATFORMS = ("gumroad", "fiverr", "upwork")  # the platforms that are live in docs/earning/platforms.json
FIELDS = ("title", "price", "description", "tags", "links", "images", "ai_disclosure", "extras")
MAX_LINKS = 20
_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
_MD_LINK = re.compile(r"\]\((https://[^)\s]+)\)")


class RunsheetError(Exception):
    """The runsheet can't be read; the message says why and holds no page text."""


@dataclass(frozen=True)
class Runsheet:
    id: str
    platform: str
    url: str
    title: str = ""
    price: Decimal | None = None
    currency: str = "USD"
    description: str = ""
    tags: tuple[str, ...] = ()
    links: tuple[str, ...] = ()
    images: int = 0
    ai_disclosure: str | None = None
    extras: dict[str, str] = field(default_factory=dict)
    planned: frozenset[str] = frozenset()
    published_at: datetime = datetime.min.replace(tzinfo=timezone.utc)

    def missing(self) -> list[str]:
        """Planned fields that hold nothing: each one is a failure."""
        have = {"title": bool(self.title.strip()), "price": self.price is not None,
                "description": bool(self.description.strip()), "tags": bool(self.tags), "links": bool(self.links),
                "images": self.images > 0, "ai_disclosure": bool((self.ai_disclosure or "").strip()),
                "extras": bool(self.extras)}
        return sorted(f for f in self.planned if not have.get(f, False))


def https_url(value: object, query_ok: bool = False) -> str:
    """`value` when it is a plain https URL with a host; raises RunsheetError otherwise."""
    if not isinstance(value, str):
        raise RunsheetError("a link is not text")
    parts = urlsplit(value.strip())
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.fragment:
        raise RunsheetError("a link is not a plain https URL")
    if parts.query and not query_ok:
        raise RunsheetError("the page URL has a query string")
    return value.strip()


def path_of(platform: str, id: str, root: Path = ROOT) -> Path:
    if platform not in PLATFORMS or not _ID.fullmatch(id):
        raise RunsheetError("unknown platform or item id")
    return root / platform / f"{id}.json"


def parse(data: object) -> Runsheet:
    """Validate one decoded runsheet. Raises RunsheetError."""
    if not isinstance(data, dict):
        raise RunsheetError("not a JSON object")
    platform, id = data.get("platform"), data.get("id")
    if platform not in PLATFORMS or not isinstance(id, str) or not _ID.fullmatch(id):
        raise RunsheetError("unknown platform or item id")
    planned = data.get("planned")
    if not isinstance(planned, list) or not planned or not all(f in FIELDS for f in planned):
        raise RunsheetError("planned must list known fields")
    price = None
    if data.get("price") not in (None, ""):
        try:
            price = Decimal(str(data["price"]))
        except InvalidOperation:
            raise RunsheetError("price is not a number") from None
        if not price.is_finite() or price < 0:
            raise RunsheetError("price is not a number")
    tags, links = data.get("tags") or [], data.get("links") or []
    extras = data.get("extras") or {}
    if (not isinstance(tags, list) or not isinstance(links, list) or not isinstance(extras, dict)
            or not all(isinstance(t, str) for t in tags)
            or not all(isinstance(k, str) and isinstance(v, str) for k, v in extras.items())):
        raise RunsheetError("tags, links or extras have the wrong shape")
    if len(links) > MAX_LINKS:
        raise RunsheetError(f"more than {MAX_LINKS} links")
    images = data.get("images", 0)
    if not isinstance(images, int) or isinstance(images, bool) or images < 0:
        raise RunsheetError("images is not a count")
    try:
        published = datetime.fromisoformat(str(data.get("published_at")).replace("Z", "+00:00"))
    except ValueError:
        raise RunsheetError("published_at is not a date") from None
    if published.tzinfo is None:
        raise RunsheetError("published_at has no time zone")
    ai = data.get("ai_disclosure")
    if ai is not None and not isinstance(ai, str):
        raise RunsheetError("ai_disclosure is not text")
    return Runsheet(id, platform, https_url(data.get("url")), str(data.get("title") or ""), price,
                    str(data.get("currency") or "USD"), str(data.get("description") or ""), tuple(tags),
                    tuple(https_url(x, query_ok=True) for x in links), images, ai, dict(extras), frozenset(planned),
                    published)


def load(path: Path) -> Runsheet:
    try:
        return parse(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        raise RunsheetError("the file can't be read") from None


def all_sheets(root: Path = ROOT) -> list[tuple[Path, Runsheet | None, str]]:
    """Every runsheet file as (path, sheet, error). A bad file has sheet None and the reason."""
    out = []
    for platform in PLATFORMS:
        try:
            files = sorted(p for p in (root / platform).glob("*.json") if not p.name.endswith(".check.json"))
        except OSError:
            continue
        for path in files:
            try:
                out.append((path, load(path), ""))
            except RunsheetError as exc:
                out.append((path, None, str(exc)))
    return out


def build(platform: str, id: str, url: str, now: datetime, *, title: str = "", price: object = None,
          description: str = "", tags: list[str] | None = None, links: list[str] | None = None, images: int = 0,
          ai_disclosure: str | None = None, extras: dict[str, str] | None = None) -> dict:
    """The JSON of a new runsheet. What the platform's public page can't show is not planned (see
    check.CHECKABLE); the rest is planned even when empty, so a field that could not be read fails the check
    instead of passing. Fiverr and Upwork are never fetched, so only their links are planned."""
    from .check import CHECKABLE

    want = {"title", "price", "description", "tags"}
    if links:
        want.add("links")
    if images:
        want.add("images")
    if ai_disclosure:
        want.add("ai_disclosure")
    if extras:
        want.add("extras")
    planned = sorted((want & CHECKABLE[platform]) | (want & {"links"}))
    return {"id": id, "platform": platform, "url": url, "title": title,
            "price": None if price is None else str(price), "currency": "USD", "description": description,
            "tags": tags or [], "links": links or [], "images": images, "ai_disclosure": ai_disclosure,
            "extras": extras or {}, "planned": planned or ["links"],
            "published_at": now.isoformat(timespec="seconds")}


def from_markdown(text: str) -> dict:
    """Title (first `# ` heading), `Price: 25`, `Tags: a, b`, https links and the description of an approved
    gig or profile markdown. A part that is not there stays empty."""
    title, price, tags, body = "", None, [], []
    for line in text.splitlines():
        stripped = line.strip()
        if not title and stripped.startswith("# "):
            title = stripped[2:].strip()
        elif stripped.lower().startswith("price:"):
            m = re.search(r"\d+(?:\.\d+)?", stripped)
            price = m.group(0) if m else None
        elif stripped.lower().startswith("tags:"):
            tags = [t.strip() for t in stripped[5:].split(",") if t.strip()]
        else:
            body.append(line)
    return {"title": title, "price": price, "tags": tags, "description": "\n".join(body).strip(),
            "links": list(dict.fromkeys(_MD_LINK.findall(text)))}


def write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)
