"""The room show's UDP link (#1719 part C2): what the leader and follower bind, what gets through and what is
dropped. A fake network: no real socket."""

import asyncio
import time

from arvex.skills._show_udp import FollowerLink, LeaderLink
from arvex.skills._show_wire import seal, stamp

from .show_link_helpers import FOLLOWER, FOLLOWER_IP, KEY, LEADER, LEADER_IP, PORT, FakeNet, wait_for

NOW = 1_700_000_000_000


def clock():
    return NOW


def follower(net, reply=True):
    got = []

    def on_packet(msg, now_ms):
        got.append(msg)
        if reply and msg["type"] == "show_hello":
            return stamp({"type": "show_hello_ok", "re": msg["nonce"]}, now_ms)
        return None

    return FollowerLink(FOLLOWER, on_packet, endpoint=net.endpoint, clock=clock), got


async def test_the_follower_binds_its_tailnet_address_only_and_the_leader_no_fixed_port():
    net = FakeNet()
    link, _ = follower(net)
    assert await link.open() and link.listening
    leader = LeaderLink(LEADER, endpoint=net.endpoint, clock=clock)
    await leader.ask(stamp({"type": "show_hello"}, NOW), "show_hello_ok", 0.2)
    assert net.binds == [(FOLLOWER_IP, PORT), (LEADER_IP, 0)]
    assert (LEADER_IP, 50000) not in net.bound  # the leader's socket closed after the exchange
    link.close()
    assert not link.listening and net.bound == {}


async def test_ask_gets_the_signed_reply_naming_the_hello():
    net = FakeNet()
    link, got = follower(net)
    await link.open()
    msg = stamp({"type": "show_hello", "sha256": "a" * 64}, NOW)
    reply = await LeaderLink(LEADER, endpoint=net.endpoint, clock=clock).ask(msg, "show_hello_ok", 0.5)
    assert reply["re"] == msg["nonce"] and got[0]["sha256"] == "a" * 64


async def test_no_answer_is_none_within_the_timeout():
    net = FakeNet()
    started = time.perf_counter()
    assert await LeaderLink(LEADER, endpoint=net.endpoint, clock=clock).ask(
        stamp({"type": "show_hello"}, NOW), "show_hello_ok", 0.3) is None
    assert time.perf_counter() - started < 0.5


async def test_a_reply_naming_another_hello_or_from_another_port_does_not_count():
    net = FakeNet()
    leader = LeaderLink(LEADER, endpoint=net.endpoint, clock=clock)

    async def answer_wrong():
        await wait_for(lambda: net.bound)  # #2206: the leader's socket is open
        (addr, proto), = net.bound.items()
        proto.datagram_received(seal(stamp({"type": "show_hello_ok", "re": "other"}, NOW), KEY), (FOLLOWER_IP, PORT))
        good = seal(stamp({"type": "show_hello_ok", "re": msg["nonce"]}, NOW), KEY)
        proto.datagram_received(good, (FOLLOWER_IP, PORT + 1))
        proto.datagram_received(good, ("100.100.9.9", PORT))

    msg = stamp({"type": "show_hello"}, NOW)
    asyncio.get_running_loop().create_task(answer_wrong())
    assert await leader.ask(msg, "show_hello_ok", 0.2) is None


async def test_the_follower_hands_on_only_good_packets():
    net = FakeNet()
    link, got = follower(net, reply=False)
    await link.open()
    good = seal(stamp({"type": "show_stop", "id": "p1"}, NOW), KEY)
    net.inject(good, ("100.100.9.9", 40000))  # wrong sender
    net.inject(seal(stamp({"type": "show_stop", "id": "p1"}, NOW), b"x" * 40), (LEADER_IP, 40000))  # bad signature
    net.inject(seal(stamp({"type": "show_stop", "id": "p1"}, NOW - 6000), KEY), (LEADER_IP, 40000))  # stale
    net.inject(good, (LEADER_IP, 40000))
    net.inject(good, (LEADER_IP, 40000))  # replayed
    assert [m["id"] for m in got] == ["p1"]


async def test_a_failing_handler_never_ends_the_link():
    net = FakeNet()

    def boom(msg, now_ms):
        raise ValueError("odd")

    link = FollowerLink(FOLLOWER, boom, endpoint=net.endpoint, clock=clock)
    await link.open()
    net.inject(seal(stamp({"type": "show_stop", "id": "p"}, NOW), KEY), (LEADER_IP, 40000))
    assert link.listening


async def test_two_opens_at_once_bind_the_port_once():
    net = FakeNet()
    link, _ = follower(net)
    assert await asyncio.gather(link.open(), link.open()) == [True, True]
    assert net.binds == [(FOLLOWER_IP, PORT)]


async def test_a_close_while_the_port_is_opening_lets_it_go():
    net = FakeNet()
    gate, opening_port = asyncio.Event(), asyncio.Event()

    async def slow(factory, local):
        opening_port.set()
        await gate.wait()
        return await net.endpoint(factory, local)

    link = FollowerLink(FOLLOWER, lambda m, n: None, endpoint=slow, clock=clock)
    opening = asyncio.get_running_loop().create_task(link.open())
    await asyncio.wait_for(opening_port.wait(), 3)
    link.close()  # "wake show off" while set-up is still opening the port
    gate.set()
    assert await opening is False
    assert not link.listening and net.bound == {}


async def test_a_bind_that_fails_is_logged_and_false(caplog):
    net = FakeNet()
    net.refuse = True
    link, _ = follower(net)
    assert await link.open() is False and not link.listening
    assert "ARVEX_SHOW_BIND" in caplog.text and FOLLOWER_IP not in caplog.text


async def test_send_puts_out_each_copy_and_closes():
    net = FakeNet()
    leader = LeaderLink(LEADER, endpoint=net.endpoint, clock=clock)
    await leader.send([stamp({"type": "show_stop", "id": "p"}, NOW) for _ in range(2)])
    assert net.types_to(FOLLOWER_IP) == ["show_stop", "show_stop"] and net.bound == {}
