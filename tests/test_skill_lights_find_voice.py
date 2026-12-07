""""Find the lights" and scenes with a moved controller (#2059), with fake lights and a fake network: the phrases,
the spoken lines, "party mode" after a move, nothing sent to another device, and the zones file's `mac`."""

from __future__ import annotations

import asyncio
from ipaddress import IPv4Address

import pytest

from arvex.skills import SkillContext
from arvex.skills import _lights_base as B
from arvex.skills._lights_base import Zone, parse_zone
from arvex.skills._lights_report import who

from .lights_find_helpers import DESKBOX, NEW, OLD, SHELF, SHELF_AT, WLED, ZONES, Net
from .lights_helpers import FakeLights, build


class Lights(FakeLights):
    """Also records the address each write went to."""

    async def _call(self, zone: Zone, what: object) -> None:
        self.calls.append((zone.name, zone.host))


def say(skill, text: str) -> str:
    request = skill.match(text)
    assert request is not None, text
    return asyncio.run(skill.run(SkillContext(), request))


def with_finder(net: Net, tmp_path, zones=ZONES, lights=None, search=True):
    skill = build(lights or Lights(), zones=zones)
    skill.finder = skill.player.finder = net.finder(tmp_path / "found.json", search=search)
    return skill


@pytest.mark.parametrize("text", ["find the lights", "Find my lights", "check the lights", "where are the lights?",
                                  "where's the lights", "lights status", "light status", "status of the lights",
                                  "are the lights working", "ARVEX, where are the lights please"])
def test_find_phrases(text):
    assert build().match(text) == ("find", "")


@pytest.mark.parametrize("text", ["how do I find the lights' IP address", "where are the lights in the shop",
                                  "check the lights in an hour", "what does lights status mean",
                                  "find light bulbs on Amazon", "lights"])
def test_not_find_phrases(text):
    assert build().match(text) != ("find", "")


def test_the_zones_file_mac_in_any_common_format_and_bad_ones_refused():
    for mac in ("b4:a6:4a:8f:99:54", "B4-A6-4A-8F-99-54", "b4a64a8f9954"):
        assert parse_zone("desk", {"host": "192.168.1.100", "mac": mac}).mac == WLED
    assert parse_zone("desk", {"host": "192.168.1.100"}).mac is None
    for bad in ("b4:a6:4a", "00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff", "01:00:5e:00:00:01", 12):
        with pytest.raises(ValueError, match="mac"):
            parse_zone("desk", {"host": "192.168.1.100", "mac": bad})


def test_party_mode_after_a_move_lights_the_new_address_and_says_nothing_about_it(tmp_path):
    lights = Lights()
    skill = with_finder(Net({NEW: WLED}, table={WLED: NEW}), tmp_path, lights=lights)
    assert say(skill, "party mode") == "Party scene on."
    asyncio.run(skill.player.stop(None))
    assert lights.calls and {host for _, host in lights.calls} == {NEW}


def test_the_clash_sends_nothing_to_the_other_device_and_says_which_zones(tmp_path):
    lights = Lights()
    zones = {**ZONES, "shelf": Zone("shelf", SHELF_AT)}
    skill = with_finder(Net({OLD: DESKBOX}), tmp_path, zones=zones, lights=lights)
    assert say(skill, "lights off") == "Lights off, but the desk lights and monitors lights didn't answer."
    assert lights.calls == [("shelf", SHELF_AT)]
    assert say(skill, "lights status") == ("Another device is on the desk and monitors lights' address, so I've "
                                           "sent it nothing. The shelf lights have no MAC address in the zones "
                                           "file, so I can't look for them.")


def test_find_the_lights_spoken_lines(tmp_path):
    assert say(with_finder(Net({OLD: WLED}), tmp_path), "find the lights") == B.FIND_ALL_USUAL
    moved = with_finder(Net({NEW: WLED}, table={WLED: NEW}), tmp_path / "a")
    assert say(moved, "where are the lights") == "The lights had moved to a new address. I found them and " \
                                                 "switched over."
    assert say(moved, "where are the lights") == B.FIND_ALL_USUAL  # the saved address is the usual one now
    assert say(with_finder(Net({}), tmp_path / "b"), "lights status") == ("I can't find the lights on the network. "
                                                                          "Are they switched on?")
    off = with_finder(Net({}, table={WLED: NEW}), tmp_path / "c", search=False)
    assert say(off, "lights status") == "The lights aren't answering at the usual address, and searching is " \
                                        "switched off."


def test_two_controllers_one_missing_names_it_and_says_the_rest_are_fine(tmp_path):
    zones = {**ZONES, "shelf": Zone("shelf", SHELF_AT, mac=SHELF)}
    skill = with_finder(Net({OLD: WLED}), tmp_path, zones=zones)
    assert say(skill, "check my lights") == ("I can't find the shelf lights on the network. Are they switched on? "
                                             "The rest are where they should be.")


def test_more_than_two_problems_are_counted_and_long_zone_lists_shortened(tmp_path):
    names = ["a", "b", "c", "d"]
    macs = [bytes([2, 0, 0, 0, 0, i]) for i in range(4)]
    zones = {n: Zone(n, IPv4Address(f"192.168.1.{10 + i}"), mac=macs[i]) for i, n in enumerate(names)}
    zones.update({f"desk_{i}": Zone(f"desk_{i}", OLD, i, (i * 10, i * 10 + 9), WLED) for i in range(5)})
    skill = with_finder(Net({OLD: WLED}), tmp_path, zones=zones)
    said = say(skill, "find the lights")
    assert said.count("I can't find") == 2 and "2 more need a look. The log has the details." in said
    assert said.endswith("The rest are where they should be.")
    assert who(tuple(zones[f"desk_{i}"] for i in range(5)), False) == "The desk 0, desk 1 and 3 more lights"


def test_find_with_no_mac_anywhere_switched_off_or_not_set(monkeypatch):
    assert say(build(), "find the lights") == B.FIND_NONE_HAVE_MAC
    assert say(build(zones={}), "find the lights") == B.NOT_SET
    monkeypatch.setenv("ARVEX_LIGHTS", "false")
    assert say(build(), "lights status") == B.SWITCHED_OFF


def test_setup_makes_a_finder_only_for_zones_with_a_mac(monkeypatch):
    assert build().finder is None and build().player.finder is None  # no mac: exactly as before
    skill = build(zones=ZONES)
    assert skill.finder is not None and skill.player.finder is skill.finder and skill.finder.search is True
    monkeypatch.setenv("ARVEX_LIGHTS_FIND", "false")
    assert build(zones=ZONES).finder.search is False


def test_find_does_not_stop_a_playing_scene(tmp_path):
    lights = Lights()
    skill = with_finder(Net({OLD: WLED}), tmp_path, lights=lights)

    async def go():
        ctx = SkillContext()
        await skill.run(ctx, skill.match("party mode"))
        assert await skill.run(ctx, skill.match("find the lights")) == B.FIND_ALL_USUAL
        assert await skill.player.stop(None) is True

    asyncio.run(go())
