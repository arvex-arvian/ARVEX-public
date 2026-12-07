"""The desk bridge on PRIVATE (#1664): its address check and a small client for `/press` and `/stop`.

The bridge (`open_remote.pyw`) drives the ESP32 over USB serial. ARVEX only ever calls it at one fixed address
checked once at start: `http://` to an IPv4 literal on loopback or the home network, never a hostname (DNS could
point it anywhere), no user, no query. No proxy from the environment, no redirects, no retry, a short timeout.
Log lines carry the button, the ms and the outcome, never the address.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from ipaddress import IPv4Address, ip_network
from urllib.parse import urlsplit

import aiohttp

from ._desk_words import capped_ms

log = logging.getLogger(__name__)

PRESS_TIMEOUT = 2.0  # seconds for /press, then "I can't reach the desk."
TAILNET_PRESS_TIMEOUT = 4.0  # the keyed bridge on the other laptop (#1982)
STOP_TIMEOUT = 1.0  # seconds for /stop
PRESET_MS = 500  # one M1..M4 press: the firmware's own tap length; saving needs `save=1`, which ARVEX never sends
PRESET_GAP = 1.0  # seconds from the wake press to the preset press, start to start (#1945)
# Explicit networks, not `is_private`, which also lets in link-local and 100.64/10 (as `_tv_base.LAN_NETWORKS`,
# plus loopback, where the bridge runs on PRIVATE).
DESK_NETWORKS = (ip_network("127.0.0.0/8"), ip_network("10.0.0.0/8"), ip_network("172.16.0.0/12"),
                 ip_network("192.168.0.0/16"))
TAILNET = ip_network("100.64.0.0/10")  # #1982: the other laptop's bridge, only with a key (ARVEX_DESK_KEY)
KEY_HEADER = "X-Desk-Key"

SessionFactory = Callable[[float], aiohttp.ClientSession]
Press = Callable[[str, int | None], Awaitable[bool]]


async def press_preset(press: Press, button: str, stopped: Callable[[], bool] = lambda: False,
                       clock: Callable[[], float] = time.monotonic,
                       sleep: Callable[[float], Awaitable[object]] = asyncio.sleep, gap: float = PRESET_GAP,
                       ms: int = PRESET_MS) -> bool:
    """Move the desk to preset `button` ("m1".."m4"): the keypad sleeps and its first press only wakes it (#1945),
    so press it twice, PRESET_MS each, PRESET_GAP apart. The wake press is the same preset, so a keypad that was
    awake still goes to the right height. No second press after a failed first one, or once `stopped()` (a /stop
    came in the gap). True when both presses were taken."""
    sent = clock()
    if not await press(button, ms):
        return False
    await sleep(max(0.0, sent + gap - clock()))
    if stopped():
        return False
    return await press(button, ms)


def allowed_url(url: str, keyed: bool = False) -> str | None:
    """`url` as "http://<ip>[:port]" when it is a bridge address ARVEX may call, else None. A tailnet address is
    allowed only with a key (`keyed`), since that bridge is reached from the other laptop (#1982)."""
    try:
        parts = urlsplit(url.strip())
        port = parts.port  # raises ValueError for a port that isn't a number in range
        ip = IPv4Address(parts.hostname or "")
    except ValueError:
        return None
    if parts.scheme != "http" or parts.username is not None or parts.password is not None:
        return None
    if parts.query or parts.fragment or parts.path not in ("", "/"):
        return None
    if not any(ip in net for net in DESK_NETWORKS) and not (keyed and ip in TAILNET):
        return None
    return f"http://{ip}" + (f":{port}" if port is not None else "")


def _session(timeout: float) -> aiohttp.ClientSession:
    return aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout), trust_env=False)


class DeskBridge:
    """Calls the bridge at `base` (already checked by `allowed_url`). Every call returns True only on a 200."""

    def __init__(self, base: str, session_factory: SessionFactory | None = None, key: str = "") -> None:
        self.base = base
        self._session = session_factory or _session
        # Only a tailnet bridge gets the key: plain http on the home Wi-Fi would let anyone there sniff it.
        key = key if key and IPv4Address(urlsplit(base).hostname or "") in TAILNET else ""
        self._headers = {KEY_HEADER: key} if key else {}  # never logged
        # The other laptop's bridge (keyed, over the tailnet) can take ~3 s on its first press after its serial port
        # reopens (#1982), so it gets a longer wait.
        self._press_wait = TAILNET_PRESS_TIMEOUT if key else PRESS_TIMEOUT
        self._timed_out = False

    async def press(self, button: str, ms: int | None) -> bool:
        """Press one button: "up", "down" or "m1".."m4". Never sends `save`."""
        params = {"b": button}
        ms = capped_ms(button, ms)
        if ms is not None:
            params["ms"] = str(ms)
        # The bridge answers once the press is done, so a long hold needs its own time on top (#1982: over the
        # tailnet a 1200 ms press timed out at a flat 2 s).
        self._timed_out = False
        ok = await self._get("/press", params, self._press_wait + (ms or 500) / 1000)
        log.info("Desk press %s (%s ms): %s", button, ms if ms is not None else "tap", "ok" if ok else "failed")
        if self._timed_out:  # no answer is not "no move": the press may still have run, so make sure it stops
            await self.stop()
        return ok

    async def stop(self) -> bool:
        ok = await self._get("/stop", {}, STOP_TIMEOUT)
        log.info("Desk stop: %s", "ok" if ok else "failed")
        return ok

    async def _get(self, path: str, params: dict[str, str], timeout: float) -> bool:
        try:
            return await asyncio.wait_for(self._call(path, params, timeout), timeout)
        except asyncio.CancelledError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError) as exc:
            # no answer, or cut off after sending: the press may have reached the bridge
            self._timed_out = isinstance(exc, (asyncio.TimeoutError, aiohttp.ServerDisconnectedError)) or (
                isinstance(exc, aiohttp.ClientOSError) and not isinstance(exc, aiohttp.ClientConnectorError))
            log.warning("The desk bridge didn't answer %s (%s)", path, type(exc).__name__)
            return False

    async def _call(self, path: str, params: dict[str, str], timeout: float) -> bool:
        async with self._session(timeout) as session:
            extra = {"headers": self._headers} if self._headers else {}  # only the tailnet bridge has a key
            async with session.get(self.base + path, params=params, allow_redirects=False, **extra) as response:
                if response.status != 200:
                    log.warning("The desk bridge said %d to %s", response.status, path)
                return response.status == 200
