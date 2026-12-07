"""DeskPeer in the room show (#2135): a leader with no desk asks the desk's laptop for M4 or M1, the owner moves only
through game mode's gates, and a stop crosses too. Fakes only: no socket, no bridge, no desk moves."""

import asyncio
from types import SimpleNamespace

from arvex.skills import SkillContext
from arvex.skills._desk_peer import DeskPeer
from arvex.skills._desk_peer_setup import OwnerDesk, attach, desk_peer, detach, follow_switch, shared_desk
from arvex.skills._mode_desk import ModeDesk
from arvex.skills._show_desk import ShowDesk
from arvex.skills._show_udp import LinkInbox
from arvex.skills.desk import STOPPED
from arvex.skills.room_show import RoomShowSkill
from arvex.tools.policy import ToolPolicy

from .game_mode_fakes import build, settle
from .show_link_helpers import FOLLOWER, LEADER, FakeNet
from .test_room_show import FakeDesk, make
from .test_show_desk import Clock

ON = SimpleNamespace(scenes=True, desk=False)
OFF = SimpleNamespace(scenes=False, desk=False)


class Peer:
    def __init__(self, moved=True, sent=True):
        self.moved, self.sent, self.asked, self.stops = moved, sent, [], 0

    async def ask_move(self, preset):
        self.asked.append(preset)
        return self.moved

    async def ask_stop(self):
        self.stops += 1
        return True


def leader_desk(peer, paused=False, policy=None):
    clock = Clock()
    brain = SimpleNamespace(policy=policy or ToolPolicy(), pause=SimpleNamespace(paused=paused))
    ctx = SkillContext(assistant=SimpleNamespace(skills=[], brain=brain))  # no desk skill: no bridge here
    desk = ShowDesk(ctx, clock=clock, sleep=clock.sleep)
    desk.peer = peer
    return desk


async def test_a_leader_with_no_desk_asks_for_m4_on_wake_and_m1_on_sleep():
    peer = Peer()
    desk = leader_desk(peer)
    await desk.move("wake")
    await desk.move("sleep")
    assert peer.asked == ["m4", "m1"]
    assert desk.busy()  # a plain "stop" soon after still counts as the desk's
    assert await desk.halt() is True and peer.stops == 1


async def test_the_leaders_own_gates_hold_the_ask():
    peer = Peer()
    await leader_desk(peer, paused=True).move("wake")
    assert peer.asked == []


async def test_no_peer_means_skipped_as_before():
    desk = leader_desk(None)
    await desk.move("wake")
    assert await desk.halt() is False


async def test_a_peer_that_is_not_reached_still_lets_a_stop_cross():
    peer = Peer(moved=None)  # no answer in time: the ask may still have arrived and the desk may be moving
    desk = leader_desk(peer)
    await desk.move("wake")
    assert peer.asked == ["m4"] and desk.busy()
    assert await desk.halt() is True and peer.stops == 1


async def test_an_ask_that_never_went_out_leaves_the_desk_not_busy():
    peer = Peer(moved=None, sent=False)  # this PC's link isn't open: nothing reached the other laptop
    desk = leader_desk(peer)
    await desk.move("wake")
    assert peer.asked == ["m4"] and not desk.busy()


async def test_a_peer_that_said_no_leaves_the_desk_not_busy():
    peer = Peer(moved=False)
    desk = leader_desk(peer)
    await desk.move("wake")
    assert peer.asked == ["m4"] and not desk.busy()


class FakeModeDesk:
    """A move that runs until it is halted, as a real one still travels long after the leader stopped waiting."""

    def __init__(self, allowed=True):
        self.allowed, self.started, self.halts, self.task = allowed, [], 0, None

    def start(self, button, speaker, began, voice_checked=False):
        self.started.append((button, speaker, voice_checked))
        if not self.allowed:
            return None
        self.task = asyncio.get_running_loop().create_task(asyncio.Event().wait())
        return self.task

    async def halt(self):
        self.halts += 1
        if self.task is not None:
            self.task.cancel()
        return True


async def test_the_owner_answers_once_the_move_is_under_way():
    desk = FakeModeDesk()
    assert await asyncio.wait_for(OwnerDesk(desk).on_move("m4"), 0.5) is True  # not when the move ends
    assert desk.started == [("m4", None, True)]  # the voice lock was checked on the PC that heard it
    assert await OwnerDesk(FakeModeDesk(allowed=False)).on_move("m4") is False  # a gate said no: nothing sent
    assert await OwnerDesk(desk).on_stop() is True and desk.halts == 1


async def until(check):
    async def poll():
        while not check():
            await asyncio.sleep(0.01)

    await asyncio.wait_for(poll(), 3)


async def test_end_to_end_a_long_move_is_still_stopped_from_the_leader():
    net = FakeNet()
    owner_desk = FakeModeDesk()
    owner = OwnerDesk(owner_desk)
    owner_peer = DeskPeer(LinkInbox(FOLLOWER, endpoint=net.endpoint), owner.on_move, owner.on_stop)
    lead_peer = DeskPeer(LinkInbox(LEADER, endpoint=net.endpoint), owner.on_move, owner.on_stop)
    assert await owner_peer.start() and await lead_peer.start()
    desk = leader_desk(lead_peer)
    await asyncio.wait_for(desk.move("wake"), 1.0)  # answered while the desk still travels
    assert desk.busy() and not owner_desk.task.done()
    assert await desk.halt() is True and owner_desk.halts == 1
    await until(lambda: owner_desk.task.done())
    await until(lambda: not owner_peer._jobs and not lead_peer._jobs)  # the second copies have arrived too
    assert [b for b, _, _ in owner_desk.started] == ["m4"]  # once, though every message goes twice
    await owner_peer.close()
    await lead_peer.close()


async def test_the_owner_uses_game_modes_desk_so_a_local_stop_in_the_gap_sends_no_second_tap():
    g = build()  # game mode on the desk's PC, its ModeDesk on a fake bridge and a 1 s gap the test opens
    owner = OwnerDesk(shared_desk(g.ctx))
    assert owner.desk is g.game.desk
    assert await owner.on_move("m4") is True
    await settle(lambda: g.bridge.presses == [("m4", 500)] and g.gap.asked)  # in the gap
    move = g.game.desk._task
    assert await g.game.stop_now("stop") == STOPPED  # said at this PC
    g.gap.open()
    await asyncio.wait_for(asyncio.wait({move}), 1.0)
    assert move.cancelled()
    assert g.bridge.presses == [("m4", 500)] and g.bridge.stops == 1


async def test_the_room_shows_stop_reaches_a_move_the_other_laptop_asked_for():
    g = build()
    owner = OwnerDesk(shared_desk(g.ctx))
    show_desk = FakeDesk()
    show_desk.peer = SimpleNamespace(stop_here=owner.on_stop)
    skill = RoomShowSkill(show=make(desk=show_desk)[0])
    assert await skill.stop_now(None) is None  # nothing moving yet
    await owner.on_move("m4")
    await settle(lambda: g.gap.asked)
    move = g.game.desk._task
    assert await skill.stop_now(None) == STOPPED  # the Stop button
    g.gap.open()
    await asyncio.wait_for(asyncio.wait({move}), 1.0)
    assert move.cancelled()
    assert g.bridge.presses == [("m4", 500)] and g.bridge.stops == 1


def test_without_game_mode_the_owner_keeps_one_desk_of_its_own():
    desk = shared_desk(SkillContext(assistant=SimpleNamespace(skills=[])))
    assert isinstance(desk(), ModeDesk) and desk() is desk()


def test_no_link_settings_means_no_peer():
    assert desk_peer(SkillContext(), {}) is None
    assert desk_peer(SkillContext(), {"ARVEX_SHOW_ROLE": "leader"}) is None  # the rest of the link is missing


def test_attach_needs_a_running_loop():
    show_desk = SimpleNamespace(peer=None)
    assert attach(show_desk, SkillContext(), {"ARVEX_SHOW_ROLE": "leader"}, ON) is None and show_desk.peer is None


async def test_attach_and_detach(monkeypatch):
    made = []

    class Fake:
        async def start(self):
            made.append("start")
            return True

        async def stop_here(self):
            made.append("stop")

        async def close(self):
            made.append("close")

    monkeypatch.setattr("arvex.skills._desk_peer_setup.desk_peer", lambda ctx, env: Fake())
    show_desk = SimpleNamespace(peer=None)
    peer = attach(show_desk, SkillContext(), {}, ON)
    await asyncio.sleep(0)
    assert show_desk.peer is peer and made == ["start"]
    await detach(show_desk)
    assert show_desk.peer is None and made == ["start", "stop", "close"]


async def test_the_socket_is_held_only_while_the_show_or_the_desk_is_on(monkeypatch):
    class Fake:
        async def start(self):
            return True

        async def stop_here(self):
            return None

        async def close(self):
            pass

    monkeypatch.setattr("arvex.skills._desk_peer_setup.desk_peer", lambda ctx, env: Fake())
    show = SimpleNamespace(desk=SimpleNamespace(peer=None))
    assert attach(show.desk, SkillContext(), {}, OFF) is None  # off by default: nothing opens
    await follow_switch(show, SkillContext(), {}, OFF)
    assert show.desk.peer is None
    await follow_switch(show, SkillContext(), {}, ON)
    assert show.desk.peer is not None
    await follow_switch(show, SkillContext(), {}, SimpleNamespace(scenes=False, desk=True))
    assert show.desk.peer is not None  # one still on: it stays
    await follow_switch(show, SkillContext(), {}, OFF)
    assert show.desk.peer is None


async def test_switching_off_stops_a_move_the_other_laptop_asked_for(monkeypatch):
    net = FakeNet()
    owner_desk = FakeModeDesk()
    owner = OwnerDesk(owner_desk)
    peer = DeskPeer(LinkInbox(FOLLOWER, endpoint=net.endpoint), owner.on_move, owner.on_stop)
    monkeypatch.setattr("arvex.skills._desk_peer_setup.desk_peer", lambda ctx, env: peer)
    show = SimpleNamespace(desk=SimpleNamespace(peer=None))
    await follow_switch(show, SkillContext(), {}, ON)
    await until(lambda: peer.inbox._transport is not None)
    assert await owner.on_move("m4") is True  # the leader's rise, still travelling
    await follow_switch(show, SkillContext(), {}, OFF)  # "wake show off" on the desk's PC, desk moves already off
    assert show.desk.peer is None and owner_desk.halts == 1
    await until(lambda: owner_desk.task.done())
