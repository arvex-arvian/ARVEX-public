"""Both laptops in the room show (#1719 part C2): the leader's `JoinedScreens` and the follower over a fake
network, end to end through `RoomShow`. Fake processes, monitors and sockets: no window, real socket or second PC."""

import json
import logging
import time

import pytest

from arvex.skills import _show_screens
from arvex.skills._show_follow import ShowFollower
from arvex.skills._show_joined import JoinedScreens
from arvex.skills._show_link import route_sha256
from arvex.skills._show_room import RoomShow, ShowSettings
from arvex.skills._show_screens import SandScreens
from arvex.skills._show_udp import FollowerLink, LeaderLink

from .show_link_helpers import FOLLOWER, FOLLOWER_IP, KEY, LEADER, FakeNet, follower_idle, wait_for
from .test_room_show import FakeDesk, FakeLights
from .test_sand_route import DILSHAN, PRIVATE
from .test_show_screens import Spawner


@pytest.fixture(autouse=True)
def _tkinter_found(monkeypatch):
    monkeypatch.setattr(_show_screens, "_has_tkinter", lambda: True)


class Room:
    """PRIVATE leads, DILSHAN follows, over `net`."""

    def __init__(self, net, follower_route=None, follow=True):
        self.net, self.pushed = net, []
        self.lead_spawn, self.follow_spawn = Spawner(), Spawner()
        local = SandScreens(spawn=self.lead_spawn, monitors=lambda: PRIVATE, windows=True, clock=lambda: 1000.0,
                            host="private")
        self.joined = JoinedScreens(local, LeaderLink(LEADER, endpoint=net.endpoint))
        self.lights, self.desk = FakeLights(), FakeDesk()

        async def push(text):
            self.pushed.append(text)

        self.show = RoomShow(self.joined, self.lights, self.desk, ShowSettings(scenes=True), push)
        kw = {"route_file": follower_route} if follower_route else {}
        theirs = SandScreens(spawn=self.follow_spawn, monitors=lambda: DILSHAN, windows=True, clock=lambda: 1000.0,
                             host="dilshan", **kw)
        self.follower = ShowFollower(theirs, route_sha256(theirs.cfg), lambda: True)
        self.link = FollowerLink(FOLLOWER, self.follower.on_packet, endpoint=net.endpoint)
        self.follow = follow

    async def __aenter__(self):
        if self.follow:
            await self.link.open()
        return self

    async def __aexit__(self, *exc):
        await self.show.stop()
        await self.follower.close()
        self.link.close()


async def follower_played(room, n=1):
    """The follower got the leader's nth play and has finished starting its sand."""
    await wait_for(lambda: len(room.follow_spawn.argvs) >= n)
    await follower_idle()


def start_at(argv):
    return int(argv[argv.index("--start-at") + 1]) - 1_000_000


async def test_wake_plays_on_both_laptops_with_one_joined_timeline():
    async with Room(FakeNet(delay=0.05)) as room:
        await room.show.wake("wake")
        await follower_played(room)
        lead, follow = room.lead_spawn.argvs, room.follow_spawn.argvs
        assert len(lead) == 1 and len(follow) == 1 and lead[0][-1] == "--joined" and follow[0][-1] == "--joined"
        assert "private" in lead[0] and "dilshan" in follow[0]
        assert start_at(lead[0]) == 2500 and 2420 <= start_at(follow[0]) <= 2460  # less half the ~100 ms round trip
        assert room.pushed == [] and room.lights.scenes == ["wake"]
        assert room.net.types_to(FOLLOWER_IP) == ["show_hello", "show_play", "show_play"]


async def test_a_route_mismatch_plays_solo_pushes_and_dilshan_plays_nothing(tmp_path):
    route = json.loads(SandScreens().route_file.read_text(encoding="utf-8"))
    route["shows"]["wake"]["path"][0]["dur"] = 2.0  # an old route on DILSHAN
    old = tmp_path / "screens.json"
    old.write_text(json.dumps(route), encoding="utf-8")
    async with Room(FakeNet(), follower_route=old) as room:
        await room.show.wake("wake")  # its hello and the reply are over once this returns
        await follower_idle()
        assert room.pushed == ["route mismatch on DILSHAN"]
        assert "--joined" not in room.lead_spawn.argvs[0] and room.follow_spawn.argvs == []
        assert "show_play" not in room.net.types_to(FOLLOWER_IP)


async def test_no_follower_plays_solo_within_the_hello_wait_and_pushes():
    async with Room(FakeNet(), follow=False) as room:
        started = time.perf_counter()
        task = room.show.wake("wake")
        await wait_for(lambda: room.lead_spawn.argvs)
        assert time.perf_counter() - started < 1.0  # 0.8 s hello wait, then solo
        await task
        assert room.pushed == ["follower unreachable"] and "--joined" not in room.lead_spawn.argvs[0]


async def test_a_bind_address_not_on_this_pc_plays_solo_without_a_push():
    net = FakeNet()
    net.refuse = True
    async with Room(net, follow=False) as room:
        await room.show.wake("wake")
        assert room.pushed == [] and "--joined" not in room.lead_spawn.argvs[0]


async def test_stop_clears_dilshan_within_500_ms():
    async with Room(FakeNet()) as room:
        await room.show.wake("wake")
        await follower_played(room)
        assert room.follower.screens.busy() and room.show.screens.busy()
        started = time.perf_counter()
        await room.show.stop()
        await wait_for(lambda: not room.follower.screens.busy())
        assert time.perf_counter() - started < 0.5
        assert room.net.types_to(FOLLOWER_IP)[-2:] == ["show_stop", "show_stop"]
        assert not room.show.screens.busy()


async def test_a_new_show_stops_the_followers_old_one_first():
    async with Room(FakeNet()) as room:
        await room.show.wake("wake")
        await follower_played(room)
        await room.show.sleep()  # no sand on sleep: wait for the follower to take the sleep, not for a second start
        await wait_for(lambda: room.net.types_to(FOLLOWER_IP).count("show_sleep") == 2)
        await follower_idle()
        assert room.net.types_to(FOLLOWER_IP) == ["show_hello", "show_play", "show_play", "show_stop", "show_stop",
                                                  "show_hello", "show_sleep", "show_sleep"]
        (first,) = room.follow_spawn.procs  # no sand on sleep
        assert first.returncode is not None
        await room.show.wake("wake")  # the play itself wakes the follower's screens: no stop before it
        await follower_played(room, 2)
        assert room.net.types_to(FOLLOWER_IP)[8:] == ["show_hello", "show_play", "show_play"]


async def test_a_sleeping_follower_is_woken_when_the_show_stops_or_plays_solo():
    async with Room(FakeNet()) as room:
        await room.show.sleep()
        await room.show.screens.stop()
        assert room.net.types_to(FOLLOWER_IP)[-2:] == ["show_stop", "show_stop"]
        await room.show.sleep()
        await room.show.screens.play("wake", 10, True)
        assert room.net.types_to(FOLLOWER_IP)[-2:] == ["show_stop", "show_stop"]
        await room.show.screens.stop()
        assert room.net.types_to(FOLLOWER_IP).count("show_stop") == 4  # once per sleep


async def test_the_leader_still_counts_as_busy_while_only_dilshan_plays():
    async with Room(FakeNet()) as room:
        await room.show.wake("wake")
        await follower_played(room)
        await room.joined.local.stop()  # this PC's part is over, DILSHAN's isn't
        assert room.joined.busy()


async def test_a_slow_stop_counts_against_the_hello_wait():
    asked = []

    class SlowLink:
        async def send(self, msgs):
            pass

        async def ask(self, msg, want, timeout):
            asked.append(timeout)
            return None

    mono = iter([0.0, 0.45, 0.45])  # the stop to the old show took 0.45 s
    local = SandScreens(spawn=Spawner(), monitors=lambda: PRIVATE, windows=True, host="private")
    joined = JoinedScreens(local, SlowLink(), mono=lambda: next(mono))
    joined._play = "old"
    await joined.peer_check(0.8)
    assert asked == [pytest.approx(0.35)]  # 0.8 s in all, so the outer 1.3 s wait never cuts a healthy reply


async def test_the_key_never_reaches_the_log(caplog):
    caplog.set_level(logging.DEBUG)
    async with Room(FakeNet()) as room:
        await room.show.wake("wake")
        await follower_played(room)
        room.net.inject(b'{"b": "x", "s": "y"}', ("100.100.9.9", 1))
    async with Room(FakeNet(), follow=False) as room:
        await room.show.wake("wake")
    assert KEY.decode() not in caplog.text and "Room show: DILSHAN joins the wake show" in caplog.text
