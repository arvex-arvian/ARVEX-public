"""The zones file and the WLED calls (#1702): only private IPv4 addresses, the JSON each zone gets, one call at a
time per controller, and every network failure turned into `LightsUnavailable`. `http.client.HTTPConnection` is
faked: nothing is sent."""

from __future__ import annotations

import asyncio
import http.client
import json
import time
from ipaddress import IPv4Address

import pytest

from arvex.scenes import Step, load_scenes
from arvex.skills import _lights_base as B
from arvex.skills import _lights_wled as W
from arvex.skills._lights_base import LightsUnavailable, Zone
from arvex.skills._lights_player import ScenePlayer

WHOLE = Zone("shelf", IPv4Address("192.168.1.61"))
PART = Zone("desk", IPv4Address("192.168.1.60"), 2, (150, 299))


def test_a_zone_reads_its_host_segment_and_leds():
    zone = B.parse_zone("desk", {"host": " 192.168.1.60 ", "leds": [10, 20]})
    assert (str(zone.host), zone.segment, zone.leds) == ("192.168.1.60", 0, (10, 20))
    assert B.parse_zone("shelf", {"host": "172.16.0.5", "segment": 3}).segment == 3


@pytest.mark.parametrize("name, data", [
    ("desk", {"host": "wled.local"}), ("desk", {"host": "8.8.8.8"}), ("desk", {"host": "127.0.0.1"}),
    ("desk", {"host": "169.254.1.1"}), ("desk", {"host": ""}), ("desk", {"host": 3232235836}), ("desk", {}),
    ("desk", "192.168.1.60"), ("all", {"host": "192.168.1.60"}), ("Desk", {"host": "192.168.1.60"}),
    ("desk", {"host": "192.168.1.60", "segment": 32}), ("desk", {"host": "192.168.1.60", "segment": True}),
    ("desk", {"host": "192.168.1.60", "leds": [20, 10]}), ("desk", {"host": "192.168.1.60", "leds": [0, 5000]}),
    ("desk", {"host": "192.168.1.60", "leds": "0-10"}),
])
def test_a_bad_zone_is_refused(name, data):
    with pytest.raises(ValueError):
        B.parse_zone(name, data)


def test_a_zones_file_needs_one_to_sixteen_zones():
    many = {f"z{i}": {"host": "192.168.1.60"} for i in range(B.MAX_ZONES + 1)}
    for data in ({"zones": {}}, {"zones": many}, {"zones": []}, []):
        with pytest.raises(ValueError):
            B.parse_zones(data)
    assert B.parse_zones({"example": True, "zones": {}}) is None


def test_a_whole_controller_gets_on_and_brightness_at_the_top():
    assert W.state_payload(WHOLE, {"on": True, "bri": 9}) == {"on": True, "bri": 9}
    assert W.off_payload(WHOLE) == {"on": False}


PARTY_STEP = {"on": True, "bri": 255, "fx": 9, "sx": 200, "ix": 7, "pal": 3, "col": [[255, 0, 80]]}
SEGMENT_PART = {"fx": 9, "sx": 200, "ix": 7, "pal": 3, "col": [[255, 0, 80]]}


def test_a_whole_controller_gets_effect_and_colour_in_its_segment():
    """WLED ignores fx/sx/ix/pal/col at the top level: a one-strip setup would keep its old effect and colour."""
    assert W.state_payload(WHOLE, PARTY_STEP) == {"on": True, "bri": 255, "seg": SEGMENT_PART}
    assert W.state_payload(WHOLE, {"col": [[0, 0, 255]]}) == {"seg": {"col": [[0, 0, 255]]}}


def test_a_segment_zone_gets_a_whole_party_step_in_its_segment():
    assert W.state_payload(PART, PARTY_STEP) == {
        "seg": [{"id": 2, "start": 150, "stop": 300, "on": True, "bri": 255, **SEGMENT_PART}], "on": True}


@pytest.mark.parametrize("zone", [WHOLE, PART])
def test_every_shipped_scene_step_puts_its_effect_and_colour_in_a_segment(zone):
    states = [state for scene in load_scenes().values() for step in scene.steps for state in step.zones.values()]
    assert any("fx" in state or "col" in state for state in states)
    for state in states:
        payload = W.state_payload(zone, state)
        assert set(payload) <= {"on", "bri", "seg"}
        seg = payload.get("seg", {})
        seg = seg[0] if isinstance(seg, list) else seg
        assert {k: v for k, v in state.items() if k not in W.CONTROLLER_KEYS}.items() <= seg.items()


def test_a_segment_zone_gets_only_its_segment_and_leds():
    assert W.state_payload(PART, {"on": True, "bri": 9}) == {
        "seg": [{"id": 2, "start": 150, "stop": 300, "on": True, "bri": 9}], "on": True}
    assert W.state_payload(PART, {"on": False}) == {"seg": [{"id": 2, "start": 150, "stop": 300, "on": False}]}
    assert W.off_payload(PART) == {"seg": [{"id": 2, "on": False}]}


class FakeConnection:
    made: list[FakeConnection] = []
    status = 200
    fail: Exception | None = None

    def __init__(self, host, port, timeout):
        self.host, self.port, self.timeout = host, port, timeout
        self.request_args = None
        self.closed = False
        FakeConnection.made.append(self)

    def request(self, method, path, body, headers):
        if FakeConnection.fail is not None:
            raise FakeConnection.fail
        self.request_args = (method, path, json.loads(body), headers)

    def getresponse(self):
        return self

    def read(self, limit):
        assert limit == W.MAX_REPLY
        return b"{}"

    def close(self):
        self.closed = True


@pytest.fixture
def conn(monkeypatch):
    FakeConnection.made, FakeConnection.status, FakeConnection.fail = [], 200, None
    monkeypatch.setattr(http.client, "HTTPConnection", FakeConnection)
    return FakeConnection


def test_the_adapter_posts_to_the_fixed_address_and_path(conn):
    asyncio.run(W.WledAdapter(0.5).apply(PART, {"on": True}))
    made = conn.made[0]
    assert (made.host, made.port, made.timeout) == ("192.168.1.60", 80, 0.5)
    method, path, body, headers = made.request_args
    assert (method, path, headers) == ("POST", "/json/state", {"Content-Type": "application/json"})
    assert body == W.state_payload(PART, {"on": True}) and made.closed


class CountingLights:
    """Notes the most calls in flight per controller; `hang` zones never answer."""

    def __init__(self, hang: tuple[str, ...] = ()) -> None:
        self.hang, self.busy, self.most, self.done = set(hang), {}, {}, []

    async def apply(self, zone: Zone, state: dict) -> None:
        host = str(zone.host)
        self.busy[host] = self.busy.get(host, 0) + 1
        self.most[host] = max(self.most.get(host, 0), self.busy[host])
        try:
            await asyncio.sleep(3600 if zone.name in self.hang else 0.05)
            self.done.append(zone.name)
        finally:
            self.busy[host] -= 1


ONE_BOX = {n: Zone(n, IPv4Address("192.168.1.60"), i) for i, n in enumerate(("a", "b", "c"))}
ONE_BOX["shelf"] = WHOLE


def test_a_controllers_zones_go_one_at_a_time_and_controllers_go_together():
    lights = CountingLights()
    player = ScenePlayer(lights, ONE_BOX, 1.0)
    sent, failed = asyncio.run(player.frame(Step({"all": {"on": True}}, 1)))
    assert {z.name for z in sent} == set(ONE_BOX) and failed == []
    assert lights.most == {"192.168.1.60": 1, "192.168.1.61": 1}


def test_a_hung_zone_fails_its_controller_within_the_cap_and_the_others_still_answer():
    lights = CountingLights(hang=("a",))
    player = ScenePlayer(lights, ONE_BOX, 0.3)
    started = time.monotonic()
    sent, failed = asyncio.run(player.frame(Step({"all": {"on": True}}, 1)))
    assert time.monotonic() - started < 0.6
    assert [z.name for z in sent] == ["shelf"] and [z.name for z in failed] == ["a", "b", "c"]


@pytest.mark.parametrize("fail, status", [
    (None, 500), (ConnectionRefusedError(), 200), (TimeoutError(), 200), (http.client.BadStatusLine("x"), 200)])
def test_every_network_failure_is_lights_unavailable(conn, fail, status):
    conn.fail, conn.status = fail, status
    with pytest.raises(LightsUnavailable):
        asyncio.run(W.WledAdapter().off(WHOLE))
    assert conn.made[0].closed
