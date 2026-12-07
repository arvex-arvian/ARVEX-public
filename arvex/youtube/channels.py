"""ARVEX's three Shorts channels (#1042): Nova, Byte and Revo, their character, default template and posting slot.

Data only. Slots are not scheduled here (no timer posts anything), and the character images are read only from
the git-ignored `data/private/characters/<channel>/` folder on this PC. Template ids are the ones in
`docs/earning/style-library.md`, read by `arvex/youtube/styles.py`, the one source for what each template means.

This is the one source of each channel's default posting slot (#1061): Nova and Byte have one, Revo has none but
alternates two A/B slots. `youtube/slots.py` builds its defaults from here (Dilshan can move them by voice), and
nothing else keeps its own table (a test holds that).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import time
from pathlib import Path

from ..config import PROJECT_ROOT, _env_str

TIMEZONE = "Australia/Melbourne"  # a label for now; the scheduling slice uses zoneinfo
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")


@dataclass(frozen=True)
class Channel:
    id: str  # "nova" | "byte" | "revo"
    name: str  # "Nova"
    character: str  # a short description, no image data
    template: str  # a style template id; its format comes from arvex/youtube/styles.py
    slot: time | None  # local time in TIMEZONE; None when there is no fixed slot
    slot_note: str = ""
    ab_slots: tuple[time, time] | None = None  # Revo's A/B test: slot A, slot B (#1054)
    post_days: tuple[int, ...] = ()  # the weekdays it posts, Monday = 0: the week plan (#1183)
    handle: str = ""  # the public Instagram and TikTok account the Short is cross-posted to (#1122)
    hashtags: tuple[str, ...] = ()  # exactly 3, for the Reel and TikTok caption (#1122)


CHANNELS: tuple[Channel, ...] = (
    Channel("nova", "Nova", "Nova, the AI tips host", "T2", time(11, 0), post_days=(1, 4),
            handle="@aiin30seconds.ai", hashtags=("#aitips", "#ai", "#techtips")),
    Channel("byte", "Byte", "Byte, the cyber owl", "T3", time(12, 0), post_days=(2, 5),
            handle="@cloudcyber30", hashtags=("#cybersecurity", "#onlinesafety", "#techtips")),
    Channel("revo", "Revo", "Revo, the mechanic", "T1", None, "A/B test, slots A and B",
            (time(11, 0), time(18, 0)), (0, 3), handle="@enginein30", hashtags=("#cartips", "#carcare", "#mechanic")),
)

# How speech to text tends to spell each name.
_ALIASES = {
    "nova": "nova", "nover": "nova", "novah": "nova",
    "byte": "byte", "bytes": "byte", "bite": "byte", "bites": "byte", "bight": "byte",
    "revo": "revo", "rivo": "revo", "reva": "revo", "rebo": "revo", "revvo": "revo",
}

_HOURS = ["twelve", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven"]
_MINUTES = {0: "", 15: " fifteen", 30: " thirty", 45: " forty-five"}


def by_id(channel_id: object) -> Channel | None:
    return next((c for c in CHANNELS if c.id == channel_id), None)


def find(spoken: str) -> Channel | None:
    """The channel a spoken name means ("Byte", "bite", "NOVA"), or None."""
    word = re.sub(r"[^a-z]", "", spoken.lower())
    return by_id(_ALIASES.get(word))


def spoken_time(at: time) -> str:
    """11:00 -> "eleven in the morning", 12:00 -> "midday", 18:30 -> "six thirty in the evening"."""
    if at.hour == 12 and at.minute == 0:
        return "midday"
    if at.hour == 0 and at.minute == 0:
        return "midnight"
    minutes = _MINUTES.get(at.minute, f" {at.minute:02d}")
    part = "in the morning" if at.hour < 12 else "in the afternoon" if at.hour < 18 else "in the evening"
    return f"{_HOURS[at.hour % 12]}{minutes} {part}"


def youtube_id(channel: Channel) -> str | None:
    """The channel's YouTube id ("UC..."), from YOUTUBE_CHANNEL_ID_<NAME> in `.env`; None when it isn't set.
    A public id, not a secret. Changing a channel's banner checks the signed-in channel against it (#1061)."""
    value = _env_str(f"YOUTUBE_CHANNEL_ID_{channel.id.upper()}", "").strip()
    return value if re.fullmatch(r"UC[\w-]{22}", value) else None


def character_dir(channel: Channel, root: Path = PROJECT_ROOT) -> Path:
    """Where this channel's character images live: under `data/`, which git ignores."""
    return root / "data" / "private" / "characters" / channel.id


def character_images(channel: Channel, root: Path = PROJECT_ROOT) -> list[Path]:
    """The channel's character images, sorted; [] when the folder is missing or unreadable. Never raises."""
    folder = character_dir(channel, root)
    try:
        return sorted(p for p in folder.iterdir() if p.suffix.lower() in IMAGE_SUFFIXES and p.is_file())
    except OSError:
        return []
