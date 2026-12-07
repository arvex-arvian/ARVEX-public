"""The signed packets of the room show's link between the laptops (#1719 part C2), which game mode's on, off and
desk stop ride too (#1944). Pure code: no socket here.

A packet is JSON `{"b": <body text>, "s": <hex HMAC-SHA256>}`, the MAC taken over `arvex-show-v1\\n` plus the body
text with the shared `ARVEX_SHOW_KEY`. The body has `type`, `ts` (epoch ms) and a random `nonce`, plus the message's
own fields. `open_packet` drops a packet at the first check it fails, in this order: too big, not from the peer,
bad shape, bad signature, more than 5 s off, nonce already seen, unknown type. Only packets that passed the MAC go
in the nonce store, so nobody without the key can fill it. The key is never logged, pushed or spoken.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import logging
import secrets
import time
from collections import OrderedDict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

log = logging.getLogger("arvex.room_show")

PREFIX = b"arvex-show-v1\n"
MAX_PACKET = 1024
WINDOW_MS = 5000  # a packet more than this far from our clock is dropped (replays, or a PC clock that is off)
NONCE_CAP = 512
MIN_KEY = 32  # a shorter key counts as no key: no socket, solo play
DEFAULT_PORT = 21401  # not the prototype's 21400, so an old prototype follower never gets these packets
TYPES = frozenset({"show_hello", "show_hello_ok", "show_play", "show_stop", "show_dark", "show_undark",
                   "show_sleep", "show_ping", "show_pong",  # ping: "is your ARVEX there?" for the face (#1996)
                   "mode_set", "mode_stop", "mode_ok",  # game mode on both laptops (#1944 part 2, `_mode_link`)
                   "desk_move", "desk_stop", "desk_ok"})  # the desk from the other laptop (#1982, `_desk_peer`)
TAILNET = (ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48"))
NOTE_EVERY = 60.0  # at most one info line a minute about dropped packets


@dataclass(frozen=True)
class LinkSettings:
    role: str  # "leader" or "follower"
    bind: str  # this PC's tailnet address
    peer: str  # the other PC's tailnet address
    port: int
    key: bytes = field(repr=False)


def link_settings(env: Mapping[str, str]) -> tuple[LinkSettings | None, str]:
    """The link's settings, or None and the reason naming the setting (blank reason: the role is blank, solo)."""
    role = env.get("ARVEX_SHOW_ROLE", "").strip().lower()
    if not role:
        return None, ""
    if role not in ("leader", "follower"):
        return None, "ARVEX_SHOW_ROLE must be leader or follower"
    bind, peer = env.get("ARVEX_SHOW_BIND", "").strip(), env.get("ARVEX_SHOW_PEER", "").strip()
    for name, value in (("ARVEX_SHOW_BIND", bind), ("ARVEX_SHOW_PEER", peer)):
        if not tailnet(value):
            return None, f"{name} is not a tailnet address"
    key = env.get("ARVEX_SHOW_KEY", "").strip()
    if len(key) < MIN_KEY:
        return None, f"ARVEX_SHOW_KEY is not set ({MIN_KEY} characters or more)"
    raw_port = env.get("ARVEX_SHOW_PORT", "").strip()
    port = int(raw_port) if raw_port.isdigit() else (DEFAULT_PORT if not raw_port else 0)
    if not 1024 <= port <= 65535:
        return None, "ARVEX_SHOW_PORT is not a port number (1024-65535)"
    return LinkSettings(role, bind, peer, port, key.encode("utf-8")), ""


def tailnet(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return any(ip.version == net.version and ip in net for net in TAILNET)


def stamp(msg: dict[str, Any], now_ms: int) -> dict[str, Any]:
    """`msg` with its time and a fresh nonce: every packet sent, copies included, gets its own."""
    return {**msg, "ts": now_ms, "nonce": secrets.token_hex(12)}


def _mac(text: str, key: bytes) -> str:
    return hmac.new(key, PREFIX + text.encode("utf-8"), hashlib.sha256).hexdigest()


def seal(msg: dict[str, Any], key: bytes) -> bytes:
    text = json.dumps(msg, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return json.dumps({"b": text, "s": _mac(text, key)}, separators=(",", ":")).encode("ascii")


class NonceStore:
    """Nonces of packets that passed the MAC, each kept until its `ts` + 5 s, at most `cap` (oldest out first)."""

    def __init__(self, cap: int = NONCE_CAP) -> None:
        self.cap = cap
        self._until: OrderedDict[str, int] = OrderedDict()

    def __len__(self) -> int:
        return len(self._until)

    def add(self, nonce: str, ts: int, now_ms: int) -> bool:
        """False when `nonce` was seen already (a replay)."""
        for old in [n for n, until in self._until.items() if until < now_ms]:
            del self._until[old]
        if nonce in self._until:
            return False
        self._until[nonce] = ts + WINDOW_MS
        while len(self._until) > self.cap:
            self._until.popitem(last=False)
        return True


def open_packet(data: bytes, sender: str, peer: str, key: bytes, now_ms: int,
                nonces: NonceStore) -> tuple[dict[str, Any] | None, str]:
    """The body of a good packet and "", or None and why it was dropped."""
    if len(data) > MAX_PACKET:
        return None, "too big"
    if not same_ip(sender, peer):
        return None, "wrong sender"
    try:
        outer = json.loads(data)
        text, sig = outer["b"], outer["s"]
        if not isinstance(text, str) or not isinstance(sig, str):
            raise TypeError
        msg = json.loads(text)
        ts, nonce = msg["ts"], msg["nonce"]
        if not isinstance(ts, int) or isinstance(ts, bool) or not isinstance(nonce, str) or not 0 < len(nonce) <= 64 \
                or not isinstance(msg.get("type"), str):
            raise TypeError
    except (ValueError, TypeError, KeyError):
        return None, "bad shape"
    if not hmac.compare_digest(sig.encode("utf-8"), _mac(text, key).encode("ascii")):
        return None, "bad signature"
    if abs(now_ms - ts) > WINDOW_MS:
        return None, "stale"
    if not nonces.add(nonce, ts, now_ms):
        return None, "replayed"
    if msg["type"] not in TYPES:
        return None, "unknown type"
    return msg, ""


def same_ip(a: str, b: str) -> bool:
    try:
        return ipaddress.ip_address(a.split("%")[0]) == ipaddress.ip_address(b)
    except ValueError:
        return False


class DropNote:
    """Logs dropped packets: each at debug, at most one info line a minute, and once a hint about the clock when a
    signed packet is too old or new. Never the body, the key or an address."""

    def __init__(self, mono: Callable[[], float] = time.monotonic) -> None:
        self._mono = mono
        self._last = float("-inf")
        self._clock_said = False

    def __call__(self, why: str) -> None:
        log.debug("Room show: dropped a show packet (%s)", why)
        if why == "stale" and not self._clock_said:
            self._clock_said = True
            log.warning("Room show: a signed show packet was more than 5 s off; check this PC's clock")
        elif self._mono() - self._last >= NOTE_EVERY:
            self._last = self._mono()
            log.info("Room show: dropped a show packet (%s)", why)
