"""The network reads behind finding a moved controller (#2059), all faked: `/json/info`, the ARP table rows, the
capped /24 sweep, and the time caps that keep a moved controller's first command within about 6 s."""

from __future__ import annotations

import asyncio
import http.client
import json
import socket
import struct
import threading
import time
from ipaddress import IPv4Address, IPv4Network

from arvex.skills import _lights_find as F
from arvex.skills import _lights_net as N

from .lights_find_helpers import NEW, OLD, WLED, ZONES, Net


class FakeHTTP:
    """Stands in for http.client.HTTPConnection: answers with `body`, records the request."""
    body, status, made = b"", 200, []

    def __init__(self, host, port, timeout):
        FakeHTTP.made.append((host, port, timeout))

    def connect(self):
        self.sock = self

    def settimeout(self, timeout):
        FakeHTTP.made.append(("read timeout", timeout))

    def request(self, method, path, *args):
        self.sent = (method, path)

    def getresponse(self):
        return self

    def read(self, limit):
        return FakeHTTP.body[:limit]

    def close(self):
        pass


def test_info_mac_reads_wleds_mac_and_never_asks_a_public_address(monkeypatch):
    monkeypatch.setattr(N.http.client, "HTTPConnection", FakeHTTP)
    FakeHTTP.made = []
    FakeHTTP.body = json.dumps({"name": "WLED", "mac": "b4a64a8f9954"}).encode()
    assert N.info_mac(NEW, 1.0) == WLED
    # The connect gets half the time, the reads all of it (#2201).
    assert FakeHTTP.made == [("192.168.1.100", 80, 0.5), ("read timeout", 1.0)]
    assert N.info_mac(IPv4Address("8.8.8.8"), 1.0) is None and len(FakeHTTP.made) == 2
    for body in (b"not json", b"[]", json.dumps({"mac": "000000000000"}).encode(), json.dumps({}).encode()):
        FakeHTTP.body = body
        assert N.info_mac(NEW, 1.0) is None


def test_info_mac_gives_up_on_a_drip_fed_answer_within_its_timeout(monkeypatch):
    """A device that sends one byte at a time, each well inside the socket timeout, can't hold the thread."""
    server = socket.create_server(("127.0.0.1", 0))
    port = server.getsockname()[1]
    body = json.dumps({"mac": "b4a64a8f9954"}).encode()
    answer = b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(body) + body
    stop = threading.Event()

    def drip():
        conn, _ = server.accept()
        with conn:
            conn.recv(1024)
            for i in range(len(answer)):  # about 3 s in all without the deadline
                if stop.wait(0.05):
                    return
                try:
                    conn.sendall(answer[i:i + 1])
                except OSError:
                    return

    worker = threading.Thread(target=drip, daemon=True)
    worker.start()
    monkeypatch.setattr(N, "lan_host", lambda host: host)  # the test server is on loopback
    real = http.client.HTTPConnection
    monkeypatch.setattr(N.http.client, "HTTPConnection", lambda host, _port, timeout: real(host, port, timeout=timeout))
    try:
        started = time.monotonic()
        assert N.info_mac(IPv4Address("127.0.0.1"), 0.3) is None
        assert time.monotonic() - started < 1.0
    finally:
        stop.set()
        worker.join(2)
        server.close()


def row(mac: bytes, ip: str, kind: int = 3, length: int = 6) -> bytes:
    return N.ROW.pack(7, length, mac.ljust(8, b"\0"), IPv4Address(ip).packed, kind)


def test_arp_rows_keep_private_valid_entries_only():
    rows = [row(WLED, "192.168.1.100"), row(bytes.fromhex("0200000000aa"), "192.168.1.9", kind=N.INVALID_ROW),
            row(bytes.fromhex("0200000000bb"), "8.8.8.8"), row(b"\xff" * 6, "192.168.1.255"),
            row(bytes.fromhex("0200000000cc"), "10.0.0.5", length=0)]
    buf = struct.pack("<I", len(rows) + 3) + b"".join(rows)  # a count bigger than the rows is not trusted
    assert N.parse_net_table(buf) == {WLED: NEW}
    assert N.parse_net_table(b"") == {}


def test_the_arp_read_is_empty_off_windows(monkeypatch):
    monkeypatch.setattr(N.sys, "platform", "linux")
    assert N.neighbours() == {}


def test_the_sweep_finds_the_mac_skips_old_and_edge_addresses_and_stops_early(monkeypatch):
    tried: list[IPv4Address] = []

    async def fake_open(host):
        tried.append(host)
        return host == NEW

    monkeypatch.setattr(N, "_open", fake_open)
    monkeypatch.setattr(N, "info_mac", lambda host, timeout: WLED if host == NEW else None)
    found = asyncio.run(N.sweep(IPv4Network("192.168.1.0/24"), {WLED}, 2.0, frozenset({OLD})))
    assert found == {WLED: NEW}
    assert OLD not in tried and IPv4Address("192.168.1.0") not in tried and IPv4Address("192.168.1.255") not in tried


def test_the_sweep_refuses_public_or_wider_networks(monkeypatch):
    async def never(host):
        raise AssertionError("no connect expected")

    monkeypatch.setattr(N, "_open", never)
    assert asyncio.run(N.sweep(IPv4Network("8.8.8.0/24"), {WLED}, 1.0)) == {}
    assert asyncio.run(N.sweep(IPv4Network("192.168.0.0/16"), {WLED}, 1.0)) == {}


def test_the_sweep_stops_at_its_cap(monkeypatch):
    async def slow(host):
        await asyncio.sleep(3600)

    monkeypatch.setattr(N, "_open", slow)
    started = time.monotonic()
    assert asyncio.run(N.sweep(IPv4Network("192.168.1.0/24"), {WLED}, 0.2)) == {}
    assert time.monotonic() - started < 1.0


def test_a_hanging_network_still_answers_within_the_caps(tmp_path, monkeypatch):
    monkeypatch.setattr(F, "SEARCH_CAP", 0.3)
    monkeypatch.setattr(F, "PROBE_TIMEOUT", 0.1)
    net = Net({})

    async def hang(*args):
        await asyncio.sleep(3600)

    net.sweep = hang
    finder = net.finder(tmp_path / "found.json")

    async def go():
        started = time.monotonic()
        placed, skip = await finder.current(ZONES)
        return time.monotonic() - started, placed, skip

    took, placed, skip = asyncio.run(go())
    assert placed == {} and len(skip) == 2 and took < 1.0


def test_the_worst_case_budget_fits_six_seconds():
    assert F.PROBE_TIMEOUT + F.SEARCH_CAP + 1.0 <= 6.0  # probe, search, then a ~1 s frame write
