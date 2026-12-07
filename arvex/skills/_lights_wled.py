"""Talking to the WLED controllers (#1702): one `POST /json/state` per controller (#1978), standard library only.

Everything that reaches the network sits behind `LightsAdapter`, so tests use a fake. `http.client` with a fixed
address and path: no hostnames, no proxy, no redirects, and each socket step has a timeout. The calls block, so
they run in `asyncio.to_thread`; a call still running after a stop finishes in its thread and is ignored.
"""

from __future__ import annotations

import asyncio
import http.client
import json
from typing import Protocol

from ._lights_base import TIMEOUT, LightsUnavailable, Zone

MAX_REPLY = 64 * 1024  # bytes read from one answer
CONTROLLER_KEYS = ("on", "bri")  # the rest (fx, sx, ix, pal, col) are segment keys: WLED ignores them at the top


class LightsAdapter(Protocol):
    async def apply(self, zone: Zone, state: dict) -> None: ...

    async def off(self, zone: Zone) -> None: ...


def state_payload(zone: Zone, state: dict) -> dict:
    """The JSON for one zone: the whole controller, or only the zone's segment (and its LEDs)."""
    if zone.segment is None:
        payload = {key: value for key, value in state.items() if key in CONTROLLER_KEYS}
        seg = {key: value for key, value in state.items() if key not in CONTROLLER_KEYS}
        if seg:
            payload["seg"] = seg  # an object with no `id`: the controller's selected (main) segments
        return payload
    seg = {"id": zone.segment}
    if zone.leds is not None:
        seg.update(start=zone.leds[0], stop=zone.leds[1] + 1)
    seg.update(state)
    payload: dict = {"seg": [seg]}
    if state.get("on", True):
        payload["on"] = True  # a lit segment needs the controller on too; switching one zone off leaves the rest
    return payload


def host_payload(items: list[tuple[Zone, dict]]) -> dict:
    """One controller's segment zones in a single JSON (#1978): every zone's `seg` entry in one array."""
    seg: list = []
    on = False
    for zone, state in items:
        part = state_payload(zone, state)
        seg.extend(part["seg"])
        on = on or bool(part.get("on"))
    return {"seg": seg, **({"on": True} if on else {})}


def off_payload(zone: Zone) -> dict:
    return {"on": False} if zone.segment is None else {"seg": [{"id": zone.segment, "on": False}]}


class WledAdapter:
    def __init__(self, timeout: float = TIMEOUT) -> None:
        self.timeout = timeout

    def _post(self, zone: Zone, payload: dict) -> None:
        body = json.dumps(payload, separators=(",", ":")).encode()
        conn = http.client.HTTPConnection(str(zone.host), 80, timeout=self.timeout)
        try:
            conn.request("POST", "/json/state", body, {"Content-Type": "application/json"})
            reply = conn.getresponse()
            reply.read(MAX_REPLY)
            if reply.status != 200:
                raise LightsUnavailable(f"HTTP {reply.status}")
        except (OSError, http.client.HTTPException) as exc:
            raise LightsUnavailable(type(exc).__name__) from exc
        finally:
            conn.close()

    async def apply(self, zone: Zone, state: dict) -> None:
        await asyncio.to_thread(self._post, zone, state_payload(zone, state))

    async def off(self, zone: Zone) -> None:
        await asyncio.to_thread(self._post, zone, off_payload(zone))

    async def apply_host(self, items: list[tuple[Zone, dict]]) -> None:
        await asyncio.to_thread(self._post, items[0][0], host_payload(items))

    async def off_host(self, zones: list[Zone]) -> None:
        await asyncio.to_thread(self._post, zones[0], {"seg": [{"id": z.segment, "on": False} for z in zones]})
