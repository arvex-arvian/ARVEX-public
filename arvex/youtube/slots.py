"""Shorts settings Dilshan changes by voice (#1054): the voiceover voice and each channel's posting slot.

Stored in `data/youtube/shorts-settings.json`, next to the `shorts/` folder. It holds no script text. A missing or
broken file gives the defaults and never raises. A slot only says *when* an approved, private Short goes public:
nothing here schedules or uploads anything.

Each channel's "comment GUIDE" funnel (#1123) lives here too: `guide` holds its free guide's link (empty until
Dilshan adds it) and whether the funnel is on. Only a plain `https://` link is kept.

Slot times are Melbourne wall-clock times, worked out with `zoneinfo`, so daylight saving is handled. Windows
Python has no time zone database of its own, so `tzdata` is a runtime requirement there; with no database,
`zone()` raises `SlotError` and the caller uploads nothing rather than guess with local time.
"""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import time
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .channels import CHANNELS, Channel

log = logging.getLogger(__name__)

SETTINGS = "shorts-settings.json"
VERSION = 1
TZ = "Australia/Melbourne"
VOICES = ("edge", "own")
DEFAULT_VOICE = "edge"  # one Edge take; "own" is the older order (own voice, then Edge line by line)
# The channel ids from slice 1 (#1042, `arvex/youtube/channels.py`) and their spoken names.
CHANNEL_NAMES = {c.id: c.name for c in CHANNELS}
REVO = "revo"
_TEMPLATE_ID = re.compile(r"T\d{1,2}")
_GUIDE_URL = re.compile(r"https://[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?:/[A-Za-z0-9._~/%-]*)?")
GUIDE_URL_MAX = 200
# Daily Shorts (#1850): a channel with one slot gets two more, A and B, for its 2 a day. Revo keeps its own A/B.
DAILY_SETTING = "ARVEX_DAILY_SHORTS_SLOTS"  # "12:00,19:00", Melbourne time
DAILY_DEFAULT = (time(12, 0), time(19, 0))
# Slot keys: one per channel, Revo's two A/B slots and the others' daily A/B. The defaults come from channels.py,
# the one source (#1061); the daily ones from DAILY_SETTING (see `daily_defaults`).
DEFAULT_SLOTS: dict[str, time] = {
    **{c.id: c.slot for c in CHANNELS if c.slot is not None},
    **{f"{c.id}:{letter}": at for c in CHANNELS if c.ab_slots for letter, at in zip("AB", c.ab_slots, strict=True)},
    **{f"{c.id}:{letter}": at for c in CHANNELS if not c.ab_slots
       for letter, at in zip("AB", DAILY_DEFAULT, strict=True)},
}
_DAILY_KEYS = frozenset(f"{c.id}:{letter}" for c in CHANNELS if not c.ab_slots for letter in "AB")


def slot_for(channel: Channel) -> time | None:
    """`channel`'s default slot, straight from channels.py; None for Revo, which alternates A and B."""
    return channel.slot


class SlotError(Exception):
    """Melbourne time can't be worked out on this PC (no time zone data)."""


@dataclass(frozen=True)
class Guide:
    """A channel's "comment GUIDE" funnel (#1123): the free guide's link and whether the funnel is on."""

    url: str = ""  # empty until Dilshan adds the published link
    on: bool = True

    @property
    def link(self) -> str | None:
        """The link to offer, or None when the funnel is off or has no link: never promise a guide that isn't there."""
        return self.url if self.on and self.url else None


@dataclass
class ShortsSettings:
    voice: str = DEFAULT_VOICE
    slots: dict[str, time] = field(default_factory=dict)  # only the changed ones; keys from DEFAULT_SLOTS
    templates: dict[str, str] = field(default_factory=dict)  # channel id -> template id, only the changed ones
    sunday_cut: bool = True  # the Sunday Short cut from the long Nova video (#1115); "turn the Sunday Short off"

    guides: dict[str, Guide] = field(default_factory=dict)  # channel id -> its GUIDE funnel (#1123)

    def slot(self, key: str) -> time:
        if key in self.slots:
            return self.slots[key]
        return daily_defaults()["AB".index(key[-1])] if key in _DAILY_KEYS else DEFAULT_SLOTS[key]

    def guide(self, channel: str | None) -> Guide:
        """`channel`'s funnel; a channel with no entry (or no channel at all) has no link."""
        return self.guides.get(channel or "", Guide())


def settings_path(shorts_root: Path) -> Path:
    """The settings file for a Shorts root (`data/youtube/shorts`): `data/youtube/shorts-settings.json`."""
    return shorts_root.parent / SETTINGS


def daily_defaults() -> tuple[time, time]:
    """The daily A and B times from DAILY_SETTING ("12:00,19:00"); DAILY_DEFAULT when it is blank or isn't two
    different times."""
    found = [_parse_time(part.strip()) for part in os.environ.get(DAILY_SETTING, "").split(",")]
    if len(found) == 2 and found[0] is not None and found[1] is not None and found[0] != found[1]:
        return found[0], found[1]
    return DAILY_DEFAULT


def _parse_time(raw: object) -> time | None:
    if not isinstance(raw, str):
        return None
    try:
        hour, minute = (int(x) for x in raw.split(":"))
        return time(hour, minute)
    except (ValueError, TypeError):
        return None


def guide_url(raw: object) -> str:
    """`raw` when it is a plain `https://` link of at most GUIDE_URL_MAX characters, else "". The link goes into
    replies posted as Dilshan, so anything with spaces, quotes or a query string is refused."""
    if not isinstance(raw, str):
        return ""
    url = raw.strip()
    return url if len(url) <= GUIDE_URL_MAX and _GUIDE_URL.fullmatch(url) else ""


def _guides(raw: object) -> dict[str, Guide]:
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    for channel in CHANNEL_NAMES:
        entry = raw.get(channel) if isinstance(raw.get(channel), dict) else {}
        url = guide_url(entry.get("url"))
        if entry.get("url") and not url:  # the channel id only, never the text
            log.warning("The %s guide link in the Shorts settings isn't a plain https link, so it is ignored", channel)
        on = entry.get("on")
        out[channel] = Guide(url, on if isinstance(on, bool) else True)
    return out


def load(shorts_root: Path) -> ShortsSettings:
    """The saved settings, or the defaults for a missing, unreadable or broken file. Never raises."""
    try:
        data = json.loads(settings_path(shorts_root).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return ShortsSettings()
    except (OSError, ValueError) as exc:
        log.warning("Shorts settings couldn't be read (%s); using the defaults", type(exc).__name__)
        return ShortsSettings()
    if not isinstance(data, dict):
        return ShortsSettings()
    voice = data.get("voice") if data.get("voice") in VOICES else DEFAULT_VOICE
    raw = data.get("slots") if isinstance(data.get("slots"), dict) else {}
    slots = {k: t for k, v in raw.items() if k in DEFAULT_SLOTS and (t := _parse_time(v)) is not None}
    raw_templates = data.get("templates") if isinstance(data.get("templates"), dict) else {}
    templates = {k: v for k, v in raw_templates.items()
                 if k in CHANNEL_NAMES and isinstance(v, str) and _TEMPLATE_ID.fullmatch(v)}
    sunday = data.get("sunday_cut")
    return ShortsSettings(voice, slots, templates, sunday if isinstance(sunday, bool) else True,
                          _guides(data.get("guide")))


def template_for(channel: Channel, settings: ShortsSettings, known: Iterable[str] | None = None) -> str:
    """The template `channel` uses: Dilshan's saved default, else the built-in one from channels.py. A saved id
    that isn't in `known` (the style library lost it) falls back to the built-in one."""
    saved = settings.templates.get(channel.id)
    if saved is not None and (known is None or saved in set(known)):
        return saved
    return channel.template


def save(shorts_root: Path, settings: ShortsSettings) -> None:
    """Write the settings atomically. Raises OSError when it can't."""
    path = settings_path(shorts_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"version": VERSION, "voice": settings.voice, "sunday_cut": settings.sunday_cut,
            "slots": {k: v.strftime("%H:%M") for k, v in sorted(settings.slots.items())}}
    if settings.templates:  # no key means no changes, so an older ARVEX reads the file as before
        data["templates"] = dict(sorted(settings.templates.items()))
    # every channel, so Dilshan sees where each guide link goes (#1123); an older ARVEX ignores the key
    data["guide"] = {c: {"url": settings.guide(c).url, "on": settings.guide(c).on} for c in CHANNEL_NAMES}
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def zone() -> ZoneInfo:
    """Melbourne's time zone. Raises SlotError when this PC has no time zone data (Windows without tzdata)."""
    try:
        return ZoneInfo(TZ)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise SlotError("no time zone data") from None
