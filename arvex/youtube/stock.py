"""Pexels stock clips (Pexels only: nothing from YouTube or other video sites).

The key goes only in the `Authorization` header and is never logged. Only the (scrubbed) search words leave the PC.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit

import aiohttp

from .ffmpeg import ENCODE, FILL, WIDTH, FfmpegError, Runner, run_ffmpeg

log = logging.getLogger(__name__)

SEARCH_URL = "https://api.pexels.com/videos/search"
LICENCE = "Pexels License"
LICENCE_URL = "https://www.pexels.com/license/"
TRUSTED_HOSTS = ("pexels.com", "vimeocdn.com")
MAX_DOWNLOAD = 50 * 1024 * 1024
SEARCH_TIMEOUT = 10.0
DOWNLOAD_TIMEOUT = 20.0


class StockError(Exception):
    """The search or download failed. The caller falls back to a title card."""


@dataclass(frozen=True)
class StockClip:
    id: int
    link: str  # the video's page on Pexels
    file_url: str
    author: str
    author_url: str
    licence: str = LICENCE
    licence_url: str = LICENCE_URL


class StockClient(Protocol):
    async def find(self, query: str) -> StockClip | None: ...

    async def fetch(self, clip: StockClip, out: Path) -> None:
        """Save `clip` to `out` as 1080x1920 H.264 with no audio."""
        ...


def _trusted(url: str) -> bool:
    """Only https links on Pexels' own hosts and its video CDN."""
    if not url.startswith("https://"):
        return False
    host = urlsplit(url).hostname or ""
    return any(host == d or host.endswith("." + d) for d in TRUSTED_HOSTS)


def _size(f: dict, key: str) -> int:
    value = f.get(key)
    return value if isinstance(value, int) and value > 0 else 0


def pick_file(files: list[dict]) -> str | None:
    """A portrait mp4 link: the smallest one at least 1080 wide, else the biggest (a small one looks soft).

    Landscape files are never picked: fitting 16:9 into 9:16 leaves a thin strip or crops away the subject.
    """
    portrait = [f for f in files if isinstance(f, dict) and f.get("file_type") == "video/mp4"
                and isinstance(f.get("link"), str) and _trusted(f["link"])
                and _size(f, "height") > _size(f, "width") > 0]
    if not portrait:
        return None
    sharp = [f for f in portrait if _size(f, "width") >= WIDTH]
    if sharp:
        return min(sharp, key=lambda f: _size(f, "width"))["link"]
    return max(portrait, key=lambda f: _size(f, "width"))["link"]


def parse_search(data: object) -> StockClip | None:
    videos = data.get("videos") if isinstance(data, dict) else None
    for video in videos if isinstance(videos, list) else []:
        if not isinstance(video, dict) or not isinstance(video.get("id"), int):
            continue
        link = pick_file(video.get("video_files") or [])
        user = video.get("user") if isinstance(video.get("user"), dict) else {}
        if link is None or not isinstance(video.get("url"), str):
            continue
        return StockClip(video["id"], video["url"], link, str(user.get("name") or "unknown"),
                         str(user.get("url") or ""))
    return None


class PexelsClient:
    def __init__(self, key: str, runner: Runner = run_ffmpeg) -> None:
        self._key = key
        self._runner = runner

    async def find(self, query: str) -> StockClip | None:
        params = {"query": query, "orientation": "portrait", "per_page": "5"}
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=SEARCH_TIMEOUT)) as session:
                async with session.get(SEARCH_URL, params=params, headers={"Authorization": self._key}) as resp:
                    if resp.status != 200:
                        raise StockError(f"Pexels answered {resp.status}")
                    return parse_search(await resp.json(content_type=None))
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            raise StockError(f"Pexels search failed ({type(exc).__name__})") from exc

    async def fetch(self, clip: StockClip, out: Path) -> None:
        out.parent.mkdir(parents=True, exist_ok=True)
        download = out.with_suffix(".download")
        try:
            await self._download(clip.file_url, download)
            try:
                await self._runner(["-f", "mp4", "-i", str(download), "-vf", FILL, *ENCODE, str(out)], 60.0)
            except FfmpegError as exc:
                raise StockError(f"The stock clip wouldn't convert ({exc})") from exc
        except BaseException:
            out.unlink(missing_ok=True)
            raise
        finally:
            download.unlink(missing_ok=True)

    async def _download(self, url: str, to: Path) -> None:
        size = 0
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=DOWNLOAD_TIMEOUT)) as session:
                async with session.get(url) as resp:  # the file host needs no key
                    if resp.status != 200:
                        raise StockError(f"Pexels download answered {resp.status}")
                    with to.open("wb") as f:
                        async for chunk in resp.content.iter_chunked(64 * 1024):
                            size += len(chunk)
                            if size > MAX_DOWNLOAD:
                                raise StockError("The stock clip is too big")
                            f.write(chunk)
        except (aiohttp.ClientError, TimeoutError, OSError) as exc:
            raise StockError(f"Pexels download failed ({type(exc).__name__})") from exc
