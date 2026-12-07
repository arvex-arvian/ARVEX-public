"""The lights skill's settings, spoken lines and zones file (#1702).

`config/lights_zones.json` names each zone: the WLED controller's fixed address on the home network and, when one
controller drives several zones, the zone's segment and its LEDs. Only a private IPv4 address counts (`lan_host`,
as for the TV): no hostnames, so no DNS. The file in the repo holds example values and says so (`"example": true`),
so ARVEX sends nothing until Dilshan points `ARVEX_LIGHTS_ZONES` at his own copy. A zone's optional `mac` lets
ARVEX check it is talking to the right controller and find it again when the router moves it (#2059).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from ipaddress import IPv4Address
from pathlib import Path

from ..scenes import ALL_ZONES
from ._tv_base import lan_host, parse_mac

ROOT_DIR = Path(__file__).resolve().parents[2]
ZONES_FILE = ROOT_DIR / "config" / "lights_zones.json"
FOUND_FILE = ROOT_DIR / "data" / "lights_found.json"  # where a moved controller was found (#2059)
TIMEOUT = 3.0  # seconds for each step of one call to a controller (#1978: a busy PC at start-up needed more)
MIN_TIMEOUT, MAX_TIMEOUT = 0.1, 5.0
RETRY_AFTER = 1.0  # one more try this long after a controller didn't answer (#1978)
FRAME_SLACK = 0.2  # a whole frame (every zone at once) gets the timeout plus this, so the reply starts within 2 s
MAX_ZONES = 16
MAX_LEDS = 4096
MAX_SEGMENT = 31

NOT_SET = "I don't have any lights set up yet."
SWITCHED_OFF = "Light control is switched off."
NO_ANSWER = "The lights didn't answer."
NO_SCENE = "I don't have a scene called that."
NOTHING_TO_PLAY = "That scene doesn't use any of your lights."
PAUSED = "My tools are paused, so I've left the lights alone."
BUSY = "I'm running too many things at once to start the lights."
LIGHTS_OFF = "Lights off."
SCENE_ON = "{name} scene on."
SOME_FAILED = "{line}, but the {zones} didn't answer."
NO_SCENES = "I don't have any scenes yet."
SCENES = "I have the {names} scenes."
FIND_ALL_USUAL = "All your lights are where they should be."  # "find the lights" (#2059)
FIND_USUAL = "{who} are where they should be."
FIND_MOVED = "{who} had moved to a new address. I found them and switched over."
FIND_MISSING = "I can't find {who_lower} on the network. Are they switched on?"
FIND_MISSING_NO_SEARCH = "{who} aren't answering at the usual address, and searching is switched off."
FIND_WRONG = "Another device is on {whose} address, so I've sent it nothing."
FIND_REST_FINE = "The rest are where they should be."
FIND_NO_MAC = "The {zones} lights have no MAC address in the zones file, so I can't look for them."
FIND_NONE_HAVE_MAC = "None of your lights have a MAC address in the zones file yet, so I can't look for them."
FIND_TOO_MANY = "{n} more need a look. The log has the details."
_ZONE = re.compile(r"[a-z0-9_]{1,24}")


OLD_SHAPE = ("it is the old prototype shape (one wled_host and an LED range per zone). Give each zone its own "
             "object instead, such as {\"host\": \"192.168.1.100\", \"segment\": 2, \"leds\": [233, 254]}, with the "
             "segment numbers from the WLED controller; see docs/scenes.md")


class LightsUnavailable(Exception):
    """A controller can't be reached or gave a bad answer. Never spoken: the skill says its own lines."""


@dataclass(frozen=True)
class Zone:
    name: str
    host: IPv4Address
    segment: int | None = None  # a WLED segment id; None drives the whole controller
    leds: tuple[int, int] | None = None  # (first, last), both lit; sets the segment's start and stop
    mac: bytes | None = None  # the controller's MAC (#2059); None: the fixed host, unchecked, as before

    @property
    def spoken(self) -> str:
        return self.name.replace("_", " ") + " lights"


def _whole(value: object, low: int, high: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def parse_zone(name: object, data: object) -> Zone:
    """One zone from the file; raises ValueError saying what is wrong."""
    if not isinstance(name, str) or not _ZONE.fullmatch(name) or name == ALL_ZONES:
        raise ValueError("zone names are 1-24 lowercase letters, digits or _ (and not 'all')")
    if not isinstance(data, dict):
        raise ValueError(f"zone {name} must be an object such as {{\"host\": \"192.168.1.60\"}}")
    host = lan_host(data.get("host", "")) if isinstance(data.get("host"), str) else None
    if host is None:
        raise ValueError(f"zone {name}: host must be an IPv4 address on the home network")
    segment = data.get("segment")
    if segment is not None and not _whole(segment, 0, MAX_SEGMENT):
        raise ValueError(f"zone {name}: segment must be a whole number from 0 to {MAX_SEGMENT}")
    leds = data.get("leds")
    if leds is not None:
        if (not isinstance(leds, list) or len(leds) != 2 or not all(_whole(v, 0, MAX_LEDS - 1) for v in leds)
                or leds[0] > leds[1]):
            raise ValueError(f"zone {name}: leds must be [first, last], from 0 to {MAX_LEDS - 1}")
        leds = (leds[0], leds[1])
        segment = 0 if segment is None else segment
    mac = None
    if data.get("mac") is not None:
        mac = parse_mac(data["mac"]) if isinstance(data["mac"], str) else None
        if mac is None or not any(mac) or mac[0] & 1:  # all zeros, or a multicast/broadcast address
            raise ValueError(f"zone {name}: mac must be the controller's MAC address, such as b4:a6:4a:8f:99:54")
    return Zone(name, host, segment, leds, mac)


def parse_zones(data: object) -> dict[str, Zone] | None:
    """The zones in the file, or None when it still holds the example. Raises ValueError for a bad file."""
    if not isinstance(data, dict):
        raise ValueError("the zones file must be a JSON object")
    if data.get("example") is True:
        return None
    raw = data.get("zones")
    lists = isinstance(raw, dict) and any(isinstance(v, list) for v in raw.values())
    objects = isinstance(raw, dict) and bool(raw) and all(isinstance(v, dict) for v in raw.values())
    if lists or ("wled_host" in data and not objects):  # a stray wled_host beside good zones is left alone
        raise ValueError(OLD_SHAPE)  # #1978: the prototype's file, said plainly instead of a puzzling zone error
    if not isinstance(raw, dict) or not 1 <= len(raw) <= MAX_ZONES:
        raise ValueError(f"zones must name 1 to {MAX_ZONES} zones")
    return {name: parse_zone(name, value) for name, value in raw.items()}


def load_zones(path: Path) -> dict[str, Zone] | None:
    """Reads and checks the zones file. Raises OSError (not there) or ValueError (not valid)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"not valid JSON ({exc.msg})") from exc
    return parse_zones(data)


def join_names(names: list[str]) -> str:
    """"a", "a and b", "a, b and c"."""
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
