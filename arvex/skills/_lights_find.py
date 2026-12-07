"""Finding a WLED controller by its MAC when the router moves it (#2059).

A zone with a `mac` is only written to after the device at its address said that MAC (`/json/info`), once per
session and again after any failed call. The saved address (`data/lights_found.json`) and the zones file's fixed
address are asked at once; if neither is right, ARVEX reads the ARP table and then sweeps the zone's /24, at most
once a minute and within `SEARCH_CAP` seconds. A zone whose controller isn't found, or whose address answers with
another MAC (the 26 Nov clash), is skipped: nothing is sent to it, and it isn't asked again for `SEARCH_EVERY`
seconds, so a scene's other zones don't wait on it every frame. Zones without a `mac` pass straight through.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
from typing import Literal

from ._lights_base import Zone
from ._lights_net import PROBE_TIMEOUT, info_mac, neighbours, sweep
from ._lights_store import load_found, save_found
from ._tv_base import lan_host

log = logging.getLogger(__name__)

SEARCH_CAP = 4.0  # seconds for the ARP read and the sweep together, so a moved controller costs at most ~5 s
SEARCH_EVERY = 60.0  # seconds between two searches

Probe = Callable[[IPv4Address, float], "bytes | None"]
Sweeper = Callable[..., Awaitable[dict[bytes, IPv4Address]]]


@dataclass(frozen=True)
class Found:
    mac: bytes
    zones: tuple[Zone, ...]
    old: IPv4Address  # where it was last time: the saved address, else the zones file's
    new: IPv4Address | None
    how: Literal["usual", "moved", "missing", "wrong_device"]


def _by_mac(zones: dict[str, Zone]) -> dict[bytes, list[Zone]]:
    out: dict[bytes, list[Zone]] = {}
    for zone in zones.values():
        if zone.mac is not None:
            out.setdefault(zone.mac, []).append(zone)
    return out


def _names(zones: list[Zone] | tuple[Zone, ...]) -> str:
    return ", ".join(z.name for z in zones)


class ControllerFinder:
    def __init__(self, store: Path, *, search: bool = True, probe: Probe = info_mac,
                 table: Callable[[], dict[bytes, IPv4Address]] = neighbours, sweeper: Sweeper = sweep,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.store, self.search = store, search
        self.probe, self.table, self.sweeper, self.clock = probe, table, sweeper, clock
        self._checked: dict[bytes, IPv4Address] = {}  # MAC -> address it answered from this session
        self._missed: dict[bytes, float] = {}  # MAC -> when a check found nothing: no I/O for it for SEARCH_EVERY
        self._searched_at: float | None = None
        self._told: set[tuple[bytes, IPv4Address]] = set()  # wrong-device lines already logged
        self._lock = asyncio.Lock()

    async def current(self, zones: dict[str, Zone]) -> tuple[dict[str, Zone], list[Zone]]:
        """(the zones to send to, at their checked address; the zones to skip). No I/O once each MAC is checked,
        nor for a MAC whose check found nothing in the last `SEARCH_EVERY` seconds."""
        if any(self._due(mac) for mac in _by_mac(zones)):
            async with self._lock:  # one check at a time; a second caller then finds it done
                todo = {mac: zs for mac, zs in _by_mac(zones).items() if self._due(mac)}
                if todo:
                    await self._resolve(todo)
        placed: dict[str, Zone] = {}
        skip: list[Zone] = []
        for name, zone in zones.items():
            if zone.mac is None:
                placed[name] = zone
            elif zone.mac in self._checked:
                placed[name] = replace(zone, host=self._checked[zone.mac])
            else:
                skip.append(zone)
        return placed, skip

    def _due(self, mac: bytes) -> bool:
        return mac not in self._checked and self.clock() - self._missed.get(mac, float("-inf")) >= SEARCH_EVERY

    def failed(self, zones: list[Zone]) -> None:
        """These zones didn't answer: check their controller again before the next write."""
        for zone in zones:
            if zone.mac is not None:
                self._checked.pop(zone.mac, None)

    async def check_all(self, zones: dict[str, Zone]) -> list[Found]:
        """"Find the lights": checks every controller again (the search is still at most once a minute)."""
        async with self._lock:
            by_mac = _by_mac(zones)
            last = {mac: self._checked.pop(mac) for mac in by_mac if mac in self._checked}
            return await self._resolve(by_mac, last)

    async def _ask(self, hosts: set[IPv4Address]) -> dict[IPv4Address, bytes | None]:
        """Each address's MAC, all at once, each capped at PROBE_TIMEOUT."""
        async def one(host: IPv4Address) -> bytes | None:
            try:
                return await asyncio.wait_for(asyncio.to_thread(self.probe, host, PROBE_TIMEOUT), PROBE_TIMEOUT)
            except (asyncio.TimeoutError, OSError):
                return None
        order = sorted(hosts)
        return dict(zip(order, await asyncio.gather(*(one(h) for h in order)), strict=True))

    async def _resolve(self, todo: dict[bytes, list[Zone]],
                       last: dict[bytes, IPv4Address] | None = None) -> list[Found]:
        """`last`: where each MAC answered earlier this session, asked too in case saving that address failed."""
        last = last or {}
        saved = await asyncio.to_thread(load_found, self.store)
        fixed = {mac: zones[0].host for mac, zones in todo.items()}
        tried = {h for mac in todo for h in (fixed[mac], saved.get(mac), last.get(mac)) if h is not None}
        seen = await self._ask(tried)
        where = {mac: h for mac in todo for h in (last.get(mac), saved.get(mac), fixed[mac])
                 if h is not None and seen.get(h) == mac}
        missing = set(todo) - set(where)
        if missing and self.search:
            where.update(await self._search(missing, {fixed[m] for m in missing}, tried))
        out = []
        for mac, zones in todo.items():
            new, usual = where.get(mac), last.get(mac, saved.get(mac, fixed[mac]))  # usual: where it was last time
            others = {h: seen[h] for h in (fixed[mac], saved.get(mac), last.get(mac))
                      if seen.get(h) not in (None, mac)}
            for host, other in others.items():
                if (mac, host) not in self._told:
                    self._told.add((mac, host))
                    log.info("lights %s: %s is a different device (mac %s)", _names(zones), host, other.hex())
            if new is None:
                how = "wrong_device" if others else "missing"
                if self._due(mac):  # asking again within the quiet minute ("find the lights") doesn't extend it
                    self._missed[mac] = self.clock()
            else:
                how = "usual" if new == usual else "moved"
                self._checked[mac] = new
                self._missed.pop(mac, None)
                if new != usual:
                    log.info("lights %s: controller moved %s → %s", _names(zones), usual, new)
                    if new == fixed[mac]:
                        saved.pop(mac, None)
                    else:
                        saved[mac] = new
                    await asyncio.to_thread(save_found, self.store, saved)
            out.append(Found(mac, tuple(zones), usual, new, how))
        return out

    async def _search(self, macs: set[bytes], olds: set[IPv4Address],
                      tried: set[IPv4Address]) -> dict[bytes, IPv4Address]:
        """The ARP table, then a sweep of each old address's /24, then the ARP table again; MACs checked first."""
        now = self.clock()
        if self._searched_at is not None and now - self._searched_at < SEARCH_EVERY:
            log.info("Lights: searched %.0f s ago, so not again yet", now - self._searched_at)
            return {}
        self._searched_at = now
        found: dict[bytes, IPv4Address] = {}
        loop = asyncio.get_running_loop()
        end = loop.time() + SEARCH_CAP

        async def from_table() -> None:
            table = await asyncio.to_thread(self.table)
            hosts = {h for mac, h in table.items() if mac in macs - set(found) and h not in tried}
            for host, mac in (await self._ask(hosts)).items():
                if mac in macs:
                    found.setdefault(mac, host)
                    tried.add(host)

        async def look() -> None:
            await from_table()
            left = macs - set(found)
            if left:
                nets = {IPv4Network(f"{h}/24", strict=False) for h in olds}
                for part in await asyncio.gather(*(self.sweeper(n, left, max(end - loop.time(), 0.0),
                                                                frozenset(tried)) for n in nets)):
                    for mac, host in part.items():
                        if lan_host(str(host)) is not None:
                            found.setdefault(mac, host)
            if macs - set(found):
                await from_table()  # the sweep's connects fill the ARP table

        try:
            await asyncio.wait_for(look(), SEARCH_CAP)
        except asyncio.TimeoutError:
            log.info("Lights: the search stopped at its %.0f s cap", SEARCH_CAP)
        return {mac: host for mac, host in found.items() if mac in macs}
