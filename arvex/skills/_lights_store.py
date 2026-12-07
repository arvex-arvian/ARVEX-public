"""Where each moved WLED controller was last found (#2059): `data/lights_found.json`, never the zones file.

`{"<mac hex>": {"host": "192.168.1.100", "seen": "<UTC time>"}}`. Only private addresses are read or written, and
a file that is missing, broken or odd counts as empty, so a bad file never stops the lights. Written through a
temporary file and `os.replace`, so a crash mid-write keeps the old one.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from ipaddress import IPv4Address
from pathlib import Path

from ._lights_base import MAX_ZONES
from ._lights_net import usable_mac
from ._tv_base import lan_host, parse_mac

log = logging.getLogger(__name__)


def load_found(path: Path) -> dict[bytes, IPv4Address]:
    """MAC -> the address it was last found at; {} for a missing or broken file."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        log.warning("Lights: ignoring %s (%s)", path.name, type(exc).__name__)
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict[bytes, IPv4Address] = {}
    for key, value in list(data.items())[:MAX_ZONES]:
        mac = parse_mac(key) if isinstance(key, str) else None
        host = value.get("host") if isinstance(value, dict) else None
        host = lan_host(host) if isinstance(host, str) else None
        if usable_mac(mac) and host is not None:
            out[mac] = host
    return out


def save_found(path: Path, found: dict[bytes, IPv4Address]) -> bool:
    """Writes the addresses (private ones only). False, with a log line, when the file can't be written."""
    seen = datetime.now(timezone.utc).isoformat(timespec="seconds")
    data = {mac.hex(): {"host": str(host), "seen": seen} for mac, host in found.items()
            if lan_host(str(host)) is not None}
    tmp = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        log.warning("Lights: could not save %s (%s)", path.name, type(exc).__name__)
        return False
    return True
