"""Finding a moved WLED controller by its MAC (#2059), with a fake network: the MAC check, the 26 Nov address
clash, a controller found through the ARP table or the sweep, not found, the once-a-minute search, the saved
address and the zones without a MAC."""

from __future__ import annotations

import asyncio
import json
import logging
from ipaddress import IPv4Address, IPv4Network

from arvex.scenes import ALL_ZONES, Step
from arvex.skills import _lights_find as lights_find
from arvex.skills._lights_base import Zone
from arvex.skills._lights_find import SEARCH_EVERY
from arvex.skills._lights_player import ScenePlayer
from arvex.skills._lights_store import load_found

from .lights_find_helpers import DESKBOX, NEW, OLD, SHELF, SHELF_AT, WLED, ZONES, Net
from .lights_helpers import RED, FakeLights


def place(finder, zones=ZONES):
    return asyncio.run(finder.current(zones))


def test_the_right_mac_at_the_fixed_address_is_used_and_checked_only_once(tmp_path):
    net = Net({OLD: WLED})
    finder = net.finder(tmp_path / "found.json")
    placed, skip = place(finder)
    assert skip == [] and {z.host for z in placed.values()} == {OLD}
    assert net.probes == [OLD] and net.tables == 0 and net.sweeps == []
    place(finder)
    assert net.probes == [OLD]  # no I/O once checked this session
    assert not (tmp_path / "found.json").exists()


def test_another_device_on_the_address_gets_nothing_and_is_logged_once(tmp_path, caplog):
    net = Net({OLD: DESKBOX})  # the clash: the desk box ESP32 answers at the lights' address
    finder = net.finder(tmp_path / "found.json")
    with caplog.at_level(logging.INFO):
        placed, skip = place(finder)
        net.now += SEARCH_EVERY + 1
        place(finder)
    assert placed == {} and [z.name for z in skip] == ["desk", "monitors"]
    clash = [r.getMessage() for r in caplog.records if "different device" in r.getMessage()]
    assert clash == [f"lights desk, monitors: {OLD} is a different device (mac {DESKBOX.hex()})"]
    found = asyncio.run(finder.check_all(ZONES))
    assert [f.how for f in found] == ["wrong_device"]


def test_a_moved_controller_is_found_in_the_arp_table_saved_and_logged_once(tmp_path, caplog):
    net = Net({NEW: WLED}, table={WLED: NEW, DESKBOX: IPv4Address("192.168.1.50")})
    store = tmp_path / "found.json"
    finder = net.finder(store)
    with caplog.at_level(logging.INFO):
        placed, skip = place(finder)
    assert skip == [] and {z.host for z in placed.values()} == {NEW}
    assert net.sweeps == []  # the ARP table was enough
    assert load_found(store) == {WLED: NEW}
    assert [r.getMessage() for r in caplog.records if "moved" in r.getMessage()] == [
        f"lights desk, monitors: controller moved {OLD} → {NEW}"]
    caplog.clear()
    later = Net({NEW: WLED})  # the next session starts from the saved address: no search, no second log line
    with caplog.at_level(logging.INFO):
        placed, _ = place(later.finder(store))
    assert {z.host for z in placed.values()} == {NEW} and later.tables == 0
    assert not [r for r in caplog.records if "moved" in r.getMessage()]


def test_an_arp_entry_with_the_wrong_mac_at_that_address_is_not_trusted(tmp_path):
    net = Net({NEW: DESKBOX}, table={WLED: NEW})  # a stale ARP row: the device there now says another MAC
    placed, skip = place(net.finder(tmp_path / "found.json"))
    assert placed == {} and len(skip) == 2


def test_a_moved_controller_is_found_by_sweeping_the_zones_24(tmp_path):
    net = Net({}, sweep_finds={WLED: NEW})
    placed, skip = place(net.finder(tmp_path / "found.json"))
    assert skip == [] and {z.host for z in placed.values()} == {NEW}
    (swept, macs, cap, skip_hosts), = net.sweeps
    assert swept == IPv4Network("192.168.1.0/24") and macs == {WLED} and 0 < cap <= 4.0
    assert OLD in skip_hosts  # the old address was already asked
    assert net.tables == 1  # found: no second ARP read (the not-found test covers that one)


def test_a_controller_not_found_is_skipped_and_the_search_waits_a_minute(tmp_path):
    net = Net({})
    finder = net.finder(tmp_path / "found.json")
    placed, skip = place(finder)
    assert placed == {} and len(skip) == 2 and len(net.sweeps) == 1
    net.now += SEARCH_EVERY - 1
    place(finder)
    asyncio.run(finder.check_all(ZONES))
    assert len(net.sweeps) == 1 and net.tables == 2  # rate-limited: only the two addresses were asked again
    net.now += 2
    place(finder)
    assert len(net.sweeps) == 2


def test_after_a_failed_call_the_controller_is_checked_again(tmp_path):
    net = Net({OLD: WLED})
    finder = net.finder(tmp_path / "found.json")
    place(finder)
    finder.failed([ZONES["desk"]])
    net.hosts = {OLD: DESKBOX}  # the router gave the address to another device meanwhile
    placed, skip = place(finder)
    assert placed == {} and net.probes == [OLD, OLD]


def test_a_missing_controller_is_not_asked_again_every_frame_and_other_zones_play_on(tmp_path):
    lights = FakeLights()
    zones = {"shelf": Zone("shelf", SHELF_AT), "desk": ZONES["desk"]}
    net = Net({})  # the desk controller is unplugged
    player = ScenePlayer(lights, zones, 0.5, net.finder(tmp_path / "found.json"))
    step = Step({ALL_ZONES: RED}, 0)

    async def frames(n):
        return [await player.frame(step) for _ in range(n)]

    results = asyncio.run(frames(5))
    assert [z.name for z in results[-1][0]] == ["shelf"] and [z.name for z in results[-1][1]] == ["desk"]
    assert [zone for zone, _ in lights.calls] == ["shelf"] * 5
    assert net.probes == [OLD] and len(net.sweeps) == 1  # one check, then no I/O for the desk for a minute
    net.now += SEARCH_EVERY
    asyncio.run(frames(2))
    assert net.probes == [OLD, OLD] and len(net.sweeps) == 2  # a minute later: asked again, once


def test_find_the_lights_does_not_extend_the_quiet_minute_and_a_hit_ends_it(tmp_path):
    net = Net({})
    finder = net.finder(tmp_path / "found.json")
    place(finder)
    net.now += SEARCH_EVERY - 1
    asyncio.run(finder.check_all(ZONES))  # missing again, inside the minute
    net.now += 2
    net.hosts = {OLD: WLED}
    placed, skip = place(finder)
    assert skip == [] and {z.host for z in placed.values()} == {OLD}


def test_find_the_lights_keeps_the_address_found_this_session_when_saving_it_failed(tmp_path, monkeypatch):
    monkeypatch.setattr(lights_find, "save_found", lambda path, found: False)
    net = Net({NEW: WLED}, table={WLED: NEW})
    finder = net.finder(tmp_path / "found.json")
    placed, _ = place(finder)
    assert {z.host for z in placed.values()} == {NEW} and load_found(tmp_path / "found.json") == {}
    net.now += 10  # the search can't run again yet
    found = asyncio.run(finder.check_all(ZONES))
    assert [(f.how, f.new) for f in found] == [("usual", NEW)]
    assert {z.host for z in place(finder)[0].values()} == {NEW}


def test_zones_without_a_mac_pass_straight_through(tmp_path):
    zones = {"shelf": Zone("shelf", SHELF_AT), **ZONES}
    net = Net({OLD: WLED})
    placed, skip = place(net.finder(tmp_path / "found.json"), zones)
    assert placed["shelf"] is zones["shelf"] and skip == []
    assert SHELF_AT not in net.probes


def test_with_search_off_only_the_two_addresses_are_asked(tmp_path):
    net = Net({}, table={WLED: NEW}, sweep_finds={WLED: NEW})
    placed, skip = place(net.finder(tmp_path / "found.json", search=False))
    assert placed == {} and net.tables == 0 and net.sweeps == []


def test_a_broken_or_odd_store_counts_as_empty_and_public_addresses_are_dropped(tmp_path):
    store = tmp_path / "found.json"
    store.write_text("{not json", encoding="utf-8")
    assert load_found(store) == {}
    store.write_text(json.dumps({WLED.hex(): {"host": "8.8.8.8"}, SHELF.hex(): {"host": "192.168.1.70"},
                                 "zz": {"host": "192.168.1.9"}, "000000000000": {"host": "192.168.1.9"}}),
                     encoding="utf-8")
    assert load_found(store) == {SHELF: IPv4Address("192.168.1.70")}
    net = Net({OLD: WLED})
    placed, _ = place(net.finder(store))
    assert {z.host for z in placed.values()} == {OLD}
