"""Fakes for finding a moved WLED controller (#2059): a network of address -> MAC, an ARP table, a sweep and a
clock. Nothing here touches the real network."""

from __future__ import annotations

from ipaddress import IPv4Address

from arvex.skills._lights_base import Zone
from arvex.skills._lights_find import ControllerFinder

WLED = bytes.fromhex("b4a64a8f9954")
DESKBOX = bytes.fromhex("246f28aabbcc")
SHELF = bytes.fromhex("246f28112233")
OLD, NEW = IPv4Address("192.168.1.101"), IPv4Address("192.168.1.100")
SHELF_AT = IPv4Address("192.168.1.61")
ZONES = {"desk": Zone("desk", OLD, 0, (0, 149), WLED), "monitors": Zone("monitors", OLD, 1, (150, 299), WLED)}


class Net:
    """The home network: `hosts` says which MAC answers at each address. Records every probe and sweep."""

    def __init__(self, hosts: dict[IPv4Address, bytes], table: dict[bytes, IPv4Address] | None = None,
                 sweep_finds: dict[bytes, IPv4Address] | None = None) -> None:
        self.hosts = hosts
        self.arp = table or {}
        self.sweep_finds = sweep_finds or {}
        self.probes: list[IPv4Address] = []
        self.sweeps: list[tuple] = []
        self.tables = 0
        self.now = 1000.0

    def probe(self, host: IPv4Address, timeout: float) -> bytes | None:
        self.probes.append(host)
        return self.hosts.get(host)

    def table(self) -> dict[bytes, IPv4Address]:
        self.tables += 1
        return dict(self.arp)

    async def sweep(self, net, macs, cap, skip=frozenset()) -> dict[bytes, IPv4Address]:
        self.sweeps.append((net, set(macs), cap, skip))
        return {mac: host for mac, host in self.sweep_finds.items() if mac in macs and host in net}

    def clock(self) -> float:
        return self.now

    def finder(self, store, search: bool = True) -> ControllerFinder:
        return ControllerFinder(store, search=search, probe=self.probe, table=self.table, sweeper=self.sweep,
                                clock=self.clock)
