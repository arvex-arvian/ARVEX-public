"""The Reel and TikTok cross-post pack (#1122): one file per live Short, for whoever posts it by hand.

ARVEX never posts, signs in or uploads here. Once a Short is approved (`review.Review.approved()`) and the
post-upload check (#1101, `postcheck.json`) saw it public with every check passed, its folder gets:

- `crosspost.md`: for a person. Per platform the account, the file (`short.mp4`, the one YouTube got), the caption,
  the AI-label steps (`character.AI_LABEL_STEPS`) and a short checklist.
- `crosspost.json`: the same, plus what has been posted, ticked off by voice ("Nova's Short is on TikTok").

Writing a pack twice gives the same files, and a pack with anything marked posted is never rewritten. The caption is
one template: the search phrase (the Short's topic), exactly 3 hashtags (the channel's, `channels.py`), the
AI-character line, then a question for comments. Text from the script loses `#` and backticks, so the hashtag count
and the markdown stay as planned. The caption and the pack's contents live in `crosspostpack.py` (#1769).
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import postcheck
from .channels import Channel, by_id
from .crosspostpack import (  # noqa: F401  (moved in #1769; re-exported so old imports keep working)
    CAPTION_MAX,
    CHECKLIST,
    DEFAULT_QUESTION,
    PHRASE_MAX,
    PLATFORMS,
    QUESTION_MAX,
    VERSION,
    _clean,
    _read_json,
    build,
    caption,
    is_live,
    render,
)
from .plan import ShortFolder
from .review import VIDEO, Review, folder_lock
from .upload import UPLOADED, channel_of

log = logging.getLogger(__name__)

PACK_JSON = "crosspost.json"
PACK_MD = "crosspost.md"
RECENT = timedelta(days=14)  # "what needs cross-posting?" offers Shorts that went public no longer ago than this


@dataclass(frozen=True)
class Waiting:
    """A Short with a pack that isn't posted everywhere yet."""

    folder: Path
    channel: Channel
    title: str
    left: tuple[str, ...]  # platform ids not marked posted yet, in PLATFORMS order


def _write_atomic(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)  # a crash mid-write keeps the old file


def ready(folder: ShortFolder) -> Channel | None:
    """The channel to cross-post `folder` to, or None when it mustn't get a pack: not one of our channels, no
    video, not live and checked, or not approved (or changed since). The video hash is read last, as it is slowest."""
    channel = by_id(channel_of(folder))
    if channel is None or not channel.handle or not (folder.path / VIDEO).is_file() or not is_live(folder):
        return None
    return channel if Review(folder).approved() else None


def read(folder: Path) -> dict | None:
    """The saved pack, or None when there is none or it can't be read."""
    pack = _read_json(folder / PACK_JSON)
    if not isinstance(pack, dict) or not isinstance(pack.get("platforms"), dict):
        return None
    return pack if all(isinstance(pack["platforms"].get(p), dict) for p in PLATFORMS) else None


def _posted(pack: dict) -> set[str]:
    return {p for p in PLATFORMS if pack["platforms"][p].get("posted") is True}


def _save(folder: Path, pack: dict) -> None:
    _write_atomic(folder / PACK_MD, render(pack))
    _write_atomic(folder / PACK_JSON, json.dumps(pack, indent=2, ensure_ascii=False))  # last: it says a pack exists


def write(folder: ShortFolder) -> bool:
    """Write the pack when the Short is ready for one. True when the folder has a pack afterwards: a pack with
    anything marked posted is kept as it is, and one with nothing posted is removed once the Short isn't ready any
    more (edited after approval, say). Raises OSError when the files can't be written or removed."""
    with folder_lock(folder.path):
        saved = read(folder.path)
        if saved is not None and _posted(saved):
            return True
        channel = ready(folder)
        pack = build(folder, channel) if channel else None
        if pack is None:
            if saved is None and (folder.path / PACK_JSON).exists():
                return False  # a pack that can't be read (hand-edited, say) may hold ticks: leave it alone
            for name in (PACK_JSON, PACK_MD):  # .json first: it says a pack exists
                (folder.path / name).unlink(missing_ok=True)
            return False
        if pack != saved:
            _save(folder.path, pack)
        return True


def write_for(root: Path, results: list[postcheck.Result]) -> int:
    """After a post-upload check: a pack for each Short that passed. Returns how many folders have one."""
    count = 0
    for result in results:
        if result.result != "ok":
            continue
        try:
            count += write(ShortFolder(root / result.folder))
        except OSError as exc:
            log.warning("cross-post: could not write a pack (%s)", type(exc).__name__)
    return count


def _recent(path: Path, now: datetime) -> bool:
    """`path` went public no longer than RECENT ago, by the publish time in its upload record."""
    record = _read_json(path / UPLOADED)
    value = record.get("publish_at") if isinstance(record, dict) else None
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return False
    return at.tzinfo is not None and now - at <= RECENT


def refresh(root: Path, now: datetime | None = None) -> list[Waiting]:
    """Write the packs of recent Shorts that have none yet, then every recent Short with a pack still to post,
    oldest first. Shorts that went public more than RECENT ago are left out, so old ones never fill the list.
    A folder that already has a pack isn't checked again here (that would read every old video on each ask);
    `write_for` keeps the recent ones up to date after each post check."""
    now = now or datetime.now(timezone.utc)
    try:
        folders = sorted(p for p in root.iterdir() if p.is_dir() and (p / postcheck.FILE).is_file())
    except OSError:
        return []
    out = []
    for path in folders:
        if not _recent(path, now):
            continue
        pack = read(path)
        if pack is None:
            try:
                pack = read(path) if write(ShortFolder(path)) else None
            except OSError as exc:
                log.warning("cross-post: could not write a pack (%s)", type(exc).__name__)
        channel = by_id(pack.get("channel")) if pack else None
        if pack is None or channel is None:
            continue
        left = tuple(p for p in PLATFORMS if p not in _posted(pack))
        if left:
            out.append(Waiting(path, channel, str(pack.get("title") or path.name), left))
    return out


def mark(folder: Path, platforms: tuple[str, ...], now: datetime | None = None) -> tuple[str, ...] | None:
    """Mark `platforms` posted in the saved pack. Returns the platforms still left, or None when there is no pack.
    Raises OSError when it can't be saved."""
    at = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")
    with folder_lock(folder):
        pack = read(folder)
        if pack is None:
            return None
        for pid in platforms:
            if pack["platforms"][pid].get("posted") is not True:
                pack["platforms"][pid] |= {"posted": True, "posted_at": at}
        _save(folder, pack)
        return tuple(p for p in PLATFORMS if p not in _posted(pack))
