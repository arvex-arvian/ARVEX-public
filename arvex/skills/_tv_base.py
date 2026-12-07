"""The TV's fixed settings, spoken sentences, the adapter interface and the address checks (split out of
`tv.py`, #1746). `CALL_TIMEOUT` stays in `tv.py`, where the code that reads it lives."""

from __future__ import annotations

import re
from ipaddress import IPv4Address, ip_network
from typing import Literal, Protocol

App = Literal["YouTube", "Netflix"]
APPS: dict[str, App] = {"youtube": "YouTube", "netflix": "Netflix"}  # the fixed allow-list, DIAL names
STEP = 5  # volume points for "up" and "down" when no step is given
SOCKET_TIMEOUT = 1.0  # each packet, connection or read
MAX_REPLY = 64 * 1024  # bytes of any one reply from the TV
WOL_PACKETS = 3  # Wake-on-Wi-Fi drops packets
WOL_PORT = 9
SSDP_PORT = 1900

NOT_SET = "I don't know where your TV is yet."
NO_ANSWER = "The TV didn't answer."
ODD_ANSWER = "The TV gave an answer I couldn't use."
NO_APP = "That app isn't on the TV."
COULDNT_OPEN = "The TV couldn't open it."
NO_VOLUME = "Your TV doesn't let me change its volume."
ONLY_APPS = "I can only open YouTube or Netflix on the TV."
USE_REMOTE = "I can't do that yet, use the remote."
WAKING = "Waking the TV. If it stays dark, it may be off at the wall."
PAUSED = "My tools are paused, so I've left the TV alone."
SWITCHED_OFF = "TV control is switched off."
LEFT_ALONE = "Okay, I've left the TV alone."
NO_GATE = "I can't do that just now."

# Explicit networks, not `is_private`, which also lets in loopback, link-local and 100.64/10.
LAN_NETWORKS = (ip_network("10.0.0.0/8"), ip_network("172.16.0.0/12"), ip_network("192.168.0.0/16"))
DIAL_ST = "urn:dial-multiscreen-org:service:dial:1"
RC_ST = "urn:schemas-upnp-org:service:RenderingControl:1"
_MAC = re.compile(r"(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}|[0-9a-f]{12}", re.I)


class TvUnavailable(Exception):
    """The TV can't do that now. str(e) is the short spoken reason, always one of our own sentences."""


class TvAdapter(Protocol):
    """Every call blocks, so the tools run it with asyncio.to_thread."""

    def wake(self) -> None: ...
    def is_on(self) -> bool: ...
    def launch(self, app: App) -> None: ...
    def volume(self) -> tuple[int, bool]: ...
    def set_volume(self, percent: int) -> None: ...
    def set_mute(self, muted: bool) -> None: ...


def lan_host(host: str) -> IPv4Address | None:
    """`host` as an address on the home network (10/8, 172.16/12, 192.168/16), or None. Never a hostname."""
    try:
        ip = IPv4Address(host.strip())
    except ValueError:
        return None
    return ip if any(ip in net for net in LAN_NETWORKS) else None


def parse_mac(mac: str) -> bytes | None:
    """Six bytes from "AA:BB:CC:DD:EE:FF", "AA-BB-..." or "AABBCCDDEEFF", or None."""
    mac = mac.strip()
    return bytes.fromhex(re.sub(r"[:-]", "", mac)) if _MAC.fullmatch(mac) else None


def magic_packet(mac: bytes) -> bytes:
    """The Wake-on-LAN magic packet: six 0xFF bytes, then the MAC sixteen times (102 bytes)."""
    if len(mac) != 6:
        raise ValueError("a MAC address is 6 bytes")
    return b"\xff" * 6 + mac * 16


class NotConfiguredAdapter:
    """No TV address, or one ARVEX refused: every call says so and nothing is sent."""

    def _no(self, *args, **kwargs):
        raise TvUnavailable(NOT_SET)

    wake = is_on = launch = volume = set_volume = set_mute = power_off = pause = play = _no
