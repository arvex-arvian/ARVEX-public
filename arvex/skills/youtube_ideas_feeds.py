"""YouTube Shorts ideas, split out of youtube_ideas.py (#1745): the seed sources, the changelog and the RSS or
Atom feeds."""

from __future__ import annotations

import asyncio
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlparse

import aiohttp

from .youtube_ideas_store import IdeaSource, Seed
from .youtube_ideas_words import CHANGELOG_PATH, FEED_MAX_BYTES, FEED_TIMEOUT, MAX_FEEDS, MAX_SEEDS, SEED_CHARS, log

# --- sources ---


def _seed_title(text: str) -> str:
    return " ".join(text.split())[:SEED_CHARS]


def read_changelog(path: Path) -> list[Seed]:
    """The bold feature names under `### Added` of the newest three releases."""
    seeds: list[Seed] = []
    releases = 0
    in_added = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            releases += 1
            in_added = False
            if releases > 3:
                break
        elif line.startswith("### "):
            in_added = line.strip().lower() == "### added"
        elif in_added and (m := re.match(r"- \*\*(.+?)\*\*", line)):
            title = _seed_title(m.group(1).strip().rstrip("."))
            if title:
                seeds.append(Seed(title, "changelog"))
    return seeds[:MAX_SEEDS]


async def changelog_source() -> list[Seed]:
    return await asyncio.to_thread(read_changelog, CHANGELOG_PATH)


def parse_feed(body: bytes, source: str) -> list[Seed]:
    """Newest 10 item titles of an RSS or Atom feed. Feeds that declare entities are refused."""
    if b"<!DOCTYPE" in body.upper() or b"<!ENTITY" in body.upper():
        raise ValueError("feed declares entities")
    # Safe to parse: a body with DOCTYPE or ENTITY was refused above.
    root = ET.fromstring(body)  # nosec B314
    seeds: list[Seed] = []
    for el in root.iter():
        if el.tag.rsplit("}", 1)[-1] in ("item", "entry"):
            for child in el:
                if child.tag.rsplit("}", 1)[-1] == "title" and child.text and child.text.strip():
                    seeds.append(Seed(_seed_title(child.text), source))
                    break
        if len(seeds) >= 10:
            break
    return seeds


def rss_source(urls: list[str]) -> IdeaSource:
    async def fetch(session: aiohttp.ClientSession, url: str) -> list[Seed]:
        async with session.get(url, allow_redirects=False) as resp:
            if resp.status != 200:
                raise ValueError(f"status {resp.status}")
            body = await resp.content.read(FEED_MAX_BYTES + 1)
        if len(body) > FEED_MAX_BYTES:
            raise ValueError("feed too big")
        return parse_feed(body, f"rss:{urlparse(url).hostname}")

    async def source() -> list[Seed]:
        timeout = aiohttp.ClientTimeout(total=FEED_TIMEOUT)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            results = await asyncio.gather(*(fetch(session, u) for u in urls), return_exceptions=True)
        seeds: list[Seed] = []
        for result in results:
            if isinstance(result, asyncio.CancelledError):
                raise result
            if isinstance(result, BaseException):
                log.warning("A Shorts ideas feed failed (%s)", type(result).__name__)
            else:
                seeds.extend(result)
        return seeds

    return source


def feed_urls(raw: str) -> list[str]:
    """`ARVEX_YT_FEEDS`: comma-separated, https only, at most five."""
    urls = [u.strip() for u in raw.split(",") if u.strip()]
    good = [u for u in urls if urlparse(u).scheme == "https" and urlparse(u).hostname]
    if len(good) != len(urls):
        log.warning("ARVEX_YT_FEEDS: only https:// addresses are used")
    return good[:MAX_FEEDS]
