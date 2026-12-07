"""Looking on the home network for a WLED controller by its MAC (#2059), standard library only.

Three read-only ways, each with a timeout: `info_mac` asks one address for its MAC (`GET /json/info`, the same
`http.client` rules as `_lights_wled.py`: a fixed private address and path, no hostnames, no proxy, no redirects);
`neighbours` reads the Windows ARP table (`GetIpNetTable` through ctypes, no shell; `{}` anywhere else); `sweep`
tries port 80 on every address of one private /24 and asks each open one for its MAC. Nothing here listens, and
any address outside 10/8, 172.16/12 and 192.168/16 is never contacted.
"""

from __future__ import annotations

import asyncio
import ctypes
import http.client
import json
import logging
import socket
import struct
import sys
import threading
from ipaddress import IPv4Address, IPv4Network

from ._tv_base import lan_host, parse_mac

log = logging.getLogger(__name__)

MAX_REPLY = 8 * 1024  # bytes read from one /json/info answer (WLED's is about 1-2 KB)
PROBE_TIMEOUT = 1.0  # one whole /json/info call, however slowly the other side answers
CONNECT_TIMEOUT = 0.4  # the sweep's TCP connect to port 80
MAX_OPEN = 64  # sweep connects at once
ROW = struct.Struct("<II8s4sI")  # MIB_IPNETROW: dwIndex, dwPhysAddrLen, bPhysAddr[8], dwAddr, dwType
INVALID_ROW = 2  # MIB_IPNET_TYPE_INVALID
NO_ERROR, INSUFFICIENT_BUFFER = 0, 122
MAX_TABLE = 1024 * 1024  # bytes: a bigger ARP table than this is not a home network


def usable_mac(mac: bytes | None) -> bool:
    """Six bytes that name one device: not all zeros, not multicast or broadcast."""
    return mac is not None and len(mac) == 6 and any(mac) and not mac[0] & 1


def info_mac(host: IPv4Address, timeout: float) -> bytes | None:
    """The MAC WLED reports at `host` (`/json/info` "mac", 12 lowercase hex digits), or None for anything else.
    `timeout` caps the whole call: the socket's own timeout is per read, so a device that answers one byte at a
    time would otherwise hold this thread (the loop's shared default executor) for as long as it likes."""
    if lan_host(str(host)) is None:
        return None
    # The connect gets half the time, so it ends before the watchdog fires (#2201). If the deadline still passes
    # before the socket exists, `expired` says so and no request is sent: a reply that starts after the deadline
    # would have no total limit, since every slow read restarts the socket's own timeout. The reads then get the
    # whole time back, so a slow first byte is still waited for; the watchdog caps the total.
    conn = http.client.HTTPConnection(str(host), 80, timeout=timeout / 2)
    expired = threading.Event()
    watchdog = threading.Timer(timeout, _cut, (conn, expired))
    watchdog.daemon = True
    watchdog.start()
    try:
        conn.connect()
        if expired.is_set():
            return None
        conn.sock.settimeout(timeout)
        conn.request("GET", "/json/info")
        reply = conn.getresponse()
        body = reply.read(MAX_REPLY)
        if reply.status != 200:
            return None
        mac = json.loads(body).get("mac")
    except (OSError, http.client.HTTPException, ValueError, AttributeError):
        return None
    finally:
        watchdog.cancel()
        conn.close()
    found = parse_mac(mac) if isinstance(mac, str) else None
    return found if usable_mac(found) else None


def _cut(conn: http.client.HTTPConnection, expired: threading.Event | None = None) -> None:
    """`info_mac`'s deadline: shutting the socket ends a read blocked in the other thread (closing alone may not).
    `expired` is set first, so a call still connecting sends nothing once it does connect."""
    if expired is not None:
        expired.set()
    sock = getattr(conn, "sock", None)
    if sock is not None:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


def parse_net_table(buf: bytes) -> dict[bytes, IPv4Address]:
    """MAC -> address from a MIB_IPNETTABLE (a DWORD count, then 24-byte rows): private addresses, valid rows."""
    if len(buf) < 4:
        return {}
    (count,) = struct.unpack_from("<I", buf, 0)
    out: dict[bytes, IPv4Address] = {}
    for i in range(min(count, (len(buf) - 4) // ROW.size)):
        _, length, phys, addr, kind = ROW.unpack_from(buf, 4 + i * ROW.size)
        mac = phys[:6] if length == 6 else None
        host = lan_host(str(IPv4Address(addr)))  # dwAddr is in network byte order, as the bytes lie
        if kind != INVALID_ROW and usable_mac(mac) and host is not None:
            out.setdefault(mac, host)
    return out


def neighbours() -> dict[bytes, IPv4Address]:
    """The PC's ARP table as MAC -> private address; {} off Windows or on any error. Takes milliseconds."""
    if sys.platform != "win32":
        return {}
    try:
        get = ctypes.windll.iphlpapi.GetIpNetTable  # type: ignore[attr-defined]
        get.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong), ctypes.c_int]
        get.restype = ctypes.c_ulong
        size = ctypes.c_ulong(0)
        for _ in range(3):  # the table can grow between the size call and the read
            buf = ctypes.create_string_buffer(max(size.value, 4))
            result = get(buf, ctypes.byref(size), 0)
            if result == NO_ERROR:
                return parse_net_table(buf.raw)
            if result != INSUFFICIENT_BUFFER or size.value > MAX_TABLE:
                break
    except (OSError, AttributeError) as exc:
        log.info("Lights: could not read the ARP table (%s)", type(exc).__name__)
    return {}


async def _open(host: IPv4Address) -> bool:
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(str(host), 80), CONNECT_TIMEOUT)
    except (OSError, asyncio.TimeoutError):
        return False
    writer.close()
    try:
        await asyncio.wait_for(writer.wait_closed(), CONNECT_TIMEOUT)
    except (OSError, asyncio.TimeoutError):
        pass
    return True


async def sweep(net: IPv4Network, macs: set[bytes], cap: float,
                skip: frozenset[IPv4Address] = frozenset()) -> dict[bytes, IPv4Address]:
    """MAC -> address for the `macs` found in `net` (a private /24 only) within `cap` seconds, each one checked
    by its own `/json/info`. Stops as soon as every MAC is found."""
    if net.prefixlen != 24 or lan_host(str(net.network_address)) is None or not macs:
        return {}
    found: dict[bytes, IPv4Address] = {}
    gate = asyncio.Semaphore(MAX_OPEN)
    done = asyncio.Event()

    async def one(host: IPv4Address) -> None:
        async with gate:
            if done.is_set() or not await _open(host):
                return
        mac = await asyncio.to_thread(info_mac, host, PROBE_TIMEOUT)
        if mac in macs:
            found.setdefault(mac, host)
            if set(found) >= macs:
                done.set()

    work = asyncio.ensure_future(asyncio.gather(*(one(h) for h in net.hosts() if h not in skip)))  # no .0, .255
    waiter = asyncio.create_task(done.wait())
    try:
        await asyncio.wait({work, waiter}, timeout=cap, return_when=asyncio.FIRST_COMPLETED)
    finally:
        work.cancel()
        waiter.cancel()
        await asyncio.gather(work, waiter, return_exceptions=True)
    return dict(found)
