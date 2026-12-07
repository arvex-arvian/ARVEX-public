"""The desk from the other laptop (#1982): only preset moves and stops cross the signed link, each applied once,
the desk owner's own gate decides, and nothing reaches the bridge from the network. A fake network: no real socket,
no desk."""

import asyncio
import json

import pytest

from arvex.skills import _desk_peer as desk_peer
from arvex.skills._desk_peer import MIN_MOVE_MS, DeskPeer
from arvex.skills._show_udp import LinkInbox
from arvex.skills._show_wire import TYPES, seal, stamp

from .show_link_helpers import FOLLOWER, FOLLOWER_IP, KEY, LEADER, LEADER_IP, PORT, FakeNet

NOW = 1_700_000_000_000


class Side:
    def __init__(self, net, cfg, allow=True, clock=lambda: NOW):
        self.moves, self.stops, self.allow = [], 0, allow
        self.inbox = LinkInbox(cfg, endpoint=net.endpoint, clock=clock)
        self.peer = DeskPeer(self.inbox, self.on_move, self.on_stop, clock=clock)

    async def on_move(self, preset):
        self.moves.append(preset)
        return self.allow  # the desk owner's own gate: URL set, tools not paused, desk_press allowed

    async def on_stop(self):
        self.stops += 1
        return True


async def pair(**kw):
    net = FakeNet()
    leader, owner = Side(net, LEADER), Side(net, FOLLOWER, **kw)
    assert await leader.peer.start() and await owner.peer.start()
    return net, leader, owner


def sent(net, ip):
    return [json.loads(json.loads(d)["b"]) for _, (to, _p), d in net.sent if to == ip]


async def until(check, timeout=2.0):
    async def poll():
        while not check():
            await asyncio.sleep(0.01)

    await asyncio.wait_for(poll(), timeout)  # not asyncio.timeout: CI also runs Python 3.10


async def test_the_leader_asks_and_the_owner_moves_once():
    net, leader, owner = await pair()
    assert await leader.peer.ask_move("m2") is True
    await until(lambda: len(sent(net, FOLLOWER_IP)) == 2 and not leader.peer._jobs and not owner.peer._jobs)
    assert owner.moves == ["m2"] and leader.moves == []
    assert [m["type"] for m in sent(net, FOLLOWER_IP)] == ["desk_move", "desk_move"]


async def test_the_owners_gate_says_no_and_the_leader_hears_it():
    _, leader, owner = await pair(allow=False)
    assert await leader.peer.ask_move("m4") is False and owner.moves == ["m4"]


async def test_a_stop_always_gets_through():
    _, leader, owner = await pair()
    assert await leader.peer.ask_move("m2") is True
    assert await leader.peer.ask_stop() is True and owner.stops == 1


async def test_moves_too_close_together_are_refused_and_the_leader_hears_it():
    _, leader, owner = await pair()
    await leader.peer.ask_move("m2")
    assert await leader.peer.ask_move("m1") is False  # refused, not "wasn't reached"
    assert owner.moves == ["m2"] and MIN_MOVE_MS >= 1000


async def test_a_failing_move_answers_nothing_and_logs(monkeypatch, caplog):
    monkeypatch.setattr(desk_peer, "REPLY_S", 0.3)
    _, leader, owner = await pair()

    async def broken(preset):
        raise OSError("bridge gone")

    owner.peer._on_move = broken
    assert await leader.peer.ask_move("m2") is None
    await until(lambda: not owner.peer._jobs)
    assert "Desk link: a step failed (OSError)" in caplog.text


async def test_a_hung_desk_times_out_and_the_leader_gets_none(monkeypatch):
    monkeypatch.setattr(desk_peer, "WORK_S", 0.05)
    net, leader, owner = await pair()
    never = asyncio.Event()

    async def hung(preset):
        await never.wait()

    owner.peer._on_move = hung
    assert await leader.peer.ask_move("m2") is None
    oks = [m for m in sent(net, LEADER_IP) if m["type"] == "desk_ok"]
    assert len(oks) == 1 and oks[0]["moved"] is None  # an answer came, it wasn't the 1.5 s silence
    await until(lambda: not owner.peer._jobs)


async def test_asking_while_the_link_is_closed_is_none_at_once():
    net = FakeNet()
    leader = Side(net, LEADER)  # never started: the inbox isn't held
    assert await asyncio.wait_for(leader.peer.ask_move("m2"), 0.2) is None
    assert await asyncio.wait_for(leader.peer.ask_stop(), 0.2) is None
    assert net.sent == []


async def test_close_ends_a_pending_ask():
    net, leader, _ = await pair()
    net.drop = 2
    ask = asyncio.create_task(leader.peer.ask_move("m2"))
    await until(lambda: leader.peer._waits)
    await leader.peer.close()
    with pytest.raises(asyncio.CancelledError):
        await ask


async def test_only_presets_go_across():
    _, leader, _ = await pair()
    for bad in ("up", "down", "save", "m5"):
        with pytest.raises(ValueError):
            await leader.peer.ask_move(bad)


async def test_an_odd_or_unsigned_packet_moves_nothing():
    net, _, owner = await pair()
    owner.peer.handle({"type": "desk_move", "preset": "up", "id": "a1"}, NOW)  # a bad preset that got past the MAC
    owner.peer.handle({"type": "desk_move", "preset": "m2", "id": ""}, NOW)
    wrong_key = seal(stamp({"type": "desk_move", "preset": "m2", "id": "b2"}, NOW), b"x" * len(KEY))
    net.inject(wrong_key, (LEADER_IP, PORT))  # from the right address, but not signed with the key
    net.inject(seal(stamp({"type": "desk_move", "preset": "m2", "id": "c3"}, NOW), KEY), ("100.100.9.9", PORT))
    await asyncio.sleep(0.05)
    assert owner.moves == []


async def test_not_reached_is_none_and_the_types_are_known():
    net, leader, _ = await pair()
    net.drop = 2  # both copies lost
    assert await leader.peer.ask_move("m2") is None and leader.peer.sent  # it went out, no answer came
    leader.inbox.release("desk")  # this PC's link closes: nothing goes out
    assert await leader.peer.ask_move("m3") is None and not leader.peer.sent
    assert {"desk_move", "desk_stop", "desk_ok"} <= TYPES
