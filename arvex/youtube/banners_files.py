"""The channel banner files on this PC (#1061): the family photo folder, the saved options and the local preview
page. Split out of `banners.py` (#1767), where the privacy rules are described. `from arvex.youtube.banners import X`
still works for every name here."""

from __future__ import annotations

import html
import json
import os
from dataclasses import dataclass
from pathlib import Path

from ..config import PROJECT_ROOT
from .banners_draw import OPTIONS
from .channels import CHANNELS, IMAGE_SUFFIXES, Channel, by_id

OPTIONS_FILE = "options.json"  # letter -> SHA-256 of the file Dilshan is shown


@dataclass(frozen=True)
class BannerOption:
    channel_id: str
    letter: str
    path: Path
    sha256: str


def _write(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def family_dir(root: Path = PROJECT_ROOT) -> Path:
    return root / "data" / "private" / "family"


def banners_dir(channel: Channel, root: Path = PROJECT_ROOT) -> Path:
    return root / "data" / "private" / "banners" / channel.id


def family_photos(root: Path = PROJECT_ROOT) -> list[Path]:
    """The family photos, sorted; [] when the folder is missing, empty or unreadable. Never raises."""
    try:
        return sorted(p for p in family_dir(root).iterdir() if p.suffix.lower() in IMAGE_SUFFIXES and p.is_file())
    except OSError:
        return []


def load_options(channel: Channel, root: Path = PROJECT_ROOT) -> dict[str, BannerOption]:
    """The options made for `channel` that are still on disk, by letter. {} when there are none. Never raises."""
    folder = banners_dir(channel, root)
    try:
        saved = json.loads((folder / OPTIONS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(saved, dict):
        return {}
    found = {}
    for letter in OPTIONS:
        digest = saved.get(letter)
        path = folder / f"{letter}.jpg"
        if isinstance(digest, str) and len(digest) == 64 and path.is_file():
            found[letter] = BannerOption(channel.id, letter, path, digest)
    return found


def banner_file(channel_id: str, letter: str, root: Path = PROJECT_ROOT) -> Path | None:
    """The file for the preview page, or None. Both parts are looked up in fixed tables; no part of a request
    becomes a path, and the file must sit under `data/private/banners/`."""
    channel = by_id(channel_id)
    if channel is None or letter not in OPTIONS:
        return None
    try:
        path = (banners_dir(channel, root) / f"{letter}.jpg").resolve()
        base = (root / "data" / "private" / "banners").resolve()
        return path if path.is_relative_to(base) and path.is_file() else None
    except OSError:
        return None


def preview_html(root: Path = PROJECT_ROOT) -> str:
    """The local preview page: every option made, by channel. Only fixed names and letters go in it."""
    sections = []
    for channel in CHANNELS:
        options = load_options(channel, root)
        if not options:
            continue
        figures = "".join(
            f'<figure><img src="/banners/{channel.id}/{o.letter}?v={o.sha256[:12]}" alt="{html.escape(channel.name)} '
            f'banner {o.letter}" width="640" height="360"><figcaption>Banner {o.letter}</figcaption></figure>'
            for o in options.values())
        sections.append(f"<section><h2>{html.escape(channel.name)}</h2>{figures}</section>")
    body = "".join(sections) or "<p>No banners yet. Say “make the channel banners”.</p>"
    return ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>ARVEX channel banners</title>"
            "<style>body{background:#05080d;color:#e6fbff;font-family:'Segoe UI',sans-serif;margin:24px}"
            "section{margin-bottom:32px}figure{display:inline-block;margin:0 16px 16px 0}"
            "img{width:640px;height:auto;border:1px solid #2a4a5a}figcaption{margin-top:4px}</style></head><body>"
            "<h1>Channel banners</h1><p>Pick one by voice: “use banner B for Byte”. "
            "Nothing changes on YouTube until you say yes.</p>"
            f"{body}</body></html>")
