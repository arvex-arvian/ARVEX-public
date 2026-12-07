"""Channel banners for Nova, Byte and Revo from the family photos on this PC (#1061).

Rules that hold whatever calls this:
- Photos are read only from `data/private/family/`, and banners are saved only under `data/private/banners/`.
  Both are under `data/`, which git ignores. Logs give counts and letters, never a photo's file name.
- Every option is 2560x1440, under 6 MB, re-encoded from pixels with no EXIF (no GPS or camera data), and every
  photo and the channel name sit inside YouTube's 1546x423 centre safe area: each whole photo is scaled to fit
  inside it, so any face in the photo is inside too. `check` holds the file to that before anything goes up.
- `set_banner` is the only code that writes a channel's banner, and nothing calls it except Dilshan's spoken yes
  in `skills/youtube_banners.py`: no Claude tool, autopilot job or timer (a test holds this). It sends only the
  exact file Dilshan saw, and only to the channel he named: the signed-in channel is checked first.

The HTTP calls are passed in (`Http`, from `upload.py`), so tests need no network, token or channel.

Making and sending live here; the drawing and `check` (`banners_draw`) and the files and preview page
(`banners_files`) were split out (#1767). `make_banners` and `set_banner` still call `check` through this module.
Every name that moved is imported back, so `from arvex.youtube.banners import X` works.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from ..config import PROJECT_ROOT
from ..vault.types import SecretStr
from .banners_draw import (  # noqa: F401
    COLOURS,
    GAP,
    INK,
    MAX_BYTES,
    MAX_PHOTOS,
    NAME_H,
    NAME_SIZES,
    OPTIONS,
    QUALITIES,
    SAFE,
    SIZE,
    BannerError,
    Layout,
    Rect,
    _background,
    _fit,
    _jpeg,
    _name_font,
    _open_photo,
    _rounded,
    check,
    draw_banner,
    inside,
    layout,
    name_bbox,
)
from .banners_files import (  # noqa: F401
    OPTIONS_FILE,
    BannerOption,
    _write,
    banner_file,
    banners_dir,
    family_dir,
    family_photos,
    load_options,
    preview_html,
)
from .channels import Channel, by_id
from .upload import Http, UploadError

log = logging.getLogger(__name__)

APPLIED_FILE = "applied.jsonl"  # one line per banner change, with the banner it replaced
HTTP_TIMEOUT = 120.0
CHANNELS_URL = "https://www.googleapis.com/youtube/v3/channels"
BANNER_URL = "https://www.googleapis.com/upload/youtube/v3/channelBanners/insert"


def make_banners(channel: Channel, photos: list[Path], root: Path = PROJECT_ROOT) -> list[BannerOption]:
    """Options A-C for `channel`, saved as `data/private/banners/<channel>/<letter>.jpg` and checked. Sync and slow:
    run it in a thread. Raises BannerError when none of the photos can be read."""
    try:
        import PIL  # noqa: F401
    except ImportError:
        raise BannerError("the image library Pillow isn't installed") from None
    images = [img for img in (_open_photo(p) for p in photos[:MAX_PHOTOS * 2]) if img is not None][:MAX_PHOTOS]
    if not images:
        raise BannerError("none of the family photos could be opened")
    folder = banners_dir(channel, root)
    folder.mkdir(parents=True, exist_ok=True)
    made: list[BannerOption] = []
    for letter in OPTIONS:
        # C leads with a different photo than A when there is one, so the options differ for the same channel
        use = images[1:] + images[:1] if letter == "C" and len(images) > 1 else images
        data = _jpeg(draw_banner(channel, letter, use))
        path = folder / f"{letter}.jpg"
        _write(path, data)
        check(path)
        made.append(BannerOption(channel.id, letter, path, hashlib.sha256(data).hexdigest()))
    _write(folder / OPTIONS_FILE, json.dumps({o.letter: o.sha256 for o in made}, indent=2).encode("utf-8"))
    log.info("Banners: made %d options for %s from %d photos", len(made), channel.id, len(images))
    return made


def _said(text: object, limit: int = 60) -> str:
    """A channel title from YouTube, cut short and with nothing but plain characters, for speaking."""
    clean = "".join(ch for ch in str(text or "") if ch.isprintable())
    return " ".join(clean.split())[:limit] or "another channel"


async def _call(http: Http, method: str, url: str, headers: dict, body: bytes | dict) -> tuple[int, dict, dict]:
    try:
        return await asyncio.wait_for(http(method, url, headers, body), HTTP_TIMEOUT)
    except (TimeoutError, asyncio.TimeoutError):
        raise BannerError("YouTube didn't answer in time") from None
    except UploadError as exc:  # aiohttp_http's network errors; fixed text, never a URL or token
        raise BannerError(str(exc)) from None


async def connected_channel(http: Http, token: SecretStr) -> tuple[str, str, dict]:
    """The signed-in channel: (id, title, brandingSettings), read with channels.list mine=true."""
    auth = {"Authorization": f"Bearer {token.get_secret_value()}"}
    status, _, answer = await _call(http, "GET", f"{CHANNELS_URL}?part=id,snippet,brandingSettings&mine=true",
                                    auth, b"")
    if status != 200:
        raise BannerError(f"YouTube didn't say which channel is connected ({status})")
    items = answer.get("items") if isinstance(answer, dict) else None
    item = items[0] if isinstance(items, list) and items and isinstance(items[0], dict) else None
    if item is None or not isinstance(item.get("id"), str):
        raise BannerError("no YouTube channel is connected")
    branding = item.get("brandingSettings")
    if not isinstance(branding, dict):
        raise BannerError("YouTube didn't send the channel's settings")
    snippet = item.get("snippet") if isinstance(item.get("snippet"), dict) else {}
    return item["id"], _said(snippet.get("title")), branding


async def set_banner(option: BannerOption, expected_id: str, http: Http, token: SecretStr,
                     root: Path = PROJECT_ROOT) -> str:
    """Make `option` the banner of the channel `expected_id`. Returns the new banner URL.

    In order, with real checks: the file is still the one Dilshan saw and passes `check`; the signed-in channel is
    `expected_id` (otherwise nothing is uploaded); the image goes up; then the channel's whole `brandingSettings`
    goes back with only the banner changed (YouTube deletes any setting left out of an update)."""
    channel = by_id(option.channel_id)
    if channel is None or not expected_id:
        raise BannerError("I don't know that channel")
    data = await asyncio.to_thread(option.path.read_bytes)
    if hashlib.sha256(data).hexdigest() != option.sha256:
        raise BannerError("the banner changed after you saw it, so make the banners again")
    await asyncio.to_thread(check, option.path)
    channel_id, title, branding = await connected_channel(http, token)
    if channel_id != expected_id:
        raise BannerError(f"{channel.name} isn't the channel that's connected, {title} is")
    auth = {"Authorization": f"Bearer {token.get_secret_value()}"}
    status, _, answer = await _call(http, "POST", f"{BANNER_URL}?uploadType=media",
                                    {**auth, "Content-Type": "image/jpeg"}, data)
    url = answer.get("url") if isinstance(answer, dict) else None
    if status not in (200, 201) or not isinstance(url, str) or not url.startswith("https://"):
        raise BannerError(f"YouTube didn't take the banner image ({status})")
    updated = copy.deepcopy(branding)
    image = updated.get("image") if isinstance(updated.get("image"), dict) else {}
    previous = image.get("bannerExternalUrl")
    updated["image"] = {**image, "bannerExternalUrl": url}
    status, _, _ = await _call(http, "PUT", f"{CHANNELS_URL}?part=brandingSettings",
                               {**auth, "Content-Type": "application/json; charset=UTF-8"},
                               {"id": channel_id, "brandingSettings": updated})
    if status != 200:
        raise BannerError(f"YouTube took the image but didn't change the banner ({status})")
    record = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"), "channel": channel.id,
              "letter": option.letter, "sha256": option.sha256,
              "previous_banner_url": previous if isinstance(previous, str) else None}
    try:
        await asyncio.to_thread(_append, banners_dir(channel, root) / APPLIED_FILE, record)
    except OSError as exc:  # the banner did change; only the note of it is missing
        log.warning("Banners: the change wasn't noted in %s (%s)", APPLIED_FILE, type(exc).__name__)
    log.info("Banners: %s now uses option %s", channel.id, option.letter)
    return url


def _append(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")
