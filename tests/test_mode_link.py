"""Game mode's messages over the signed link (#1944 part 2): what gets through the shared inbox and what is dropped,
two copies applied once, no echo, the rate limit, a stop's answer and a link that is down. A fake network: no real
socket."""

import asyncio
import json
import logging

from arvex.skills import _mode_link
from arvex.skills._mode_link import MIN_SET_MS, ModePeer
from arvex.skills._show_udp import LinkInbox, shared_inbox
from arvex.skills._show_wire import seal, stamp

from .show_link_helpers import FOLLOWER, FOLLOWER_IP, KEY, LEADER, LEADER_IP, PORT, FakeNet

NOW = 1_700_000_000_000


class Side:
    """One laptop's inbox and game mode peer; `sets` and `stops` are what reached this PC's game mode."""

    def __init__(self, net, cfg, stopped=True, clock=lambda: NOW):
        self.sets, self.stops, self.stopped = [], 0, stopped
        self.inbox = LinkInbox(cfg, endpoint=net.endpoint, clock=clock)
        self.peer = ModePeer(self.inbox, self.on_set, self.on_stop, clock=clock)

    async def on_set(self, on, desk):
        self.sets.append((on, desk))
        return 3 if on else 0

    async def on_stop(self):
        self.stops += 1
        return self.stopped


async def pair(net=None, **kw):
    net = net or FakeNet()
    leader, follower = Side(net, LEADER, **kw), Side(net, FOLLOWER, **kw)
    assert await leader.peer.start() and await follower.peer.start()
    return net, leader, follower


def sent(net, ip):
    return [json.loads(json.loads(d)["b"]) for _, (to, _p), d in net.sent if to == ip]


async def settle(check, timeout=1.0):
    async def wait():
        while not check():
            await asyncio.sleep(0.005)

    await asyncio.wait_for(wait(), timeout)


async def test_both_inboxes_bind_the_tailnet_address_and_the_show_port_only():
    net, _, _ = await pair()
    assert net.binds == [(LEADER_IP, PORT), (FOLLOWER_IP, PORT)] and "0.0.0.0" not in str(net.binds)


async def test_the_follower_tells_the_leader_and_it_applies_two_copies_once():
    net, leader, follower = await pair()
    follower.peer.send_set(True, True)
    assert [m["type"] for m in sent(net, LEADER_IP)] == ["mode_set"]  # the first copy is out at once
    await settle(lambda: len(sent(net, LEADER_IP)) == 2 and len(sent(net, FOLLOWER_IP)) == 1)
    await asyncio.sleep(0.05)
    one, two = sent(net, LEADER_IP)
    assert one["id"] == two["id"] and one["nonce"] != two["nonce"]
    assert leader.sets == [(True, True)] and follower.sets == []
    ok, = sent(net, FOLLOWER_IP)
    assert ok["type"] == "mode_ok" and ok["re"] == one["id"] and ok["black"] == 3


async def test_a_received_message_is_never_sent_back():
    net, leader, follower = await pair()
    leader.peer.send_set(False, False)
    await settle(lambda: follower.sets == [(False, False)])
    await asyncio.sleep(0.15)
    assert [m["type"] for m in sent(net, LEADER_IP)] == ["mode_ok"]  # its one answer, no mode_set


async def test_desk_is_never_true_with_off():
    net, leader, follower = await pair()
    follower.peer.send_set(False, True)
    await settle(lambda: leader.sets)
    assert leader.sets == [(False, False)]


async def test_the_leader_never_takes_a_show_packet():
    net, leader, _ = await pair()
    got = []
    leader.inbox.route("mode_", lambda m, n: got.append(m))
    net.inject(seal(stamp({"type": "show_play", "id": "p", "show": "wake"}, NOW), KEY), (FOLLOWER_IP, PORT),
               to=(LEADER_IP, PORT))
    assert got == []


async def test_bad_packets_never_reach_game_mode():
    net, leader, _ = await pair()
    body = {"type": "mode_set", "mode": "game", "on": True, "desk": True}
    to = (LEADER_IP, PORT)
    net.inject(seal(stamp({**body, "id": "a1"}, NOW), KEY), ("100.100.9.9", PORT), to=to)  # wrong peer
    net.inject(seal(stamp({**body, "id": "a2"}, NOW), b"x" * 40), (FOLLOWER_IP, PORT), to=to)  # bad signature
    net.inject(json.dumps({"b": json.dumps(stamp({**body, "id": "a3"}, NOW))}).encode(), (FOLLOWER_IP, PORT),
               to=to)  # unsigned
    net.inject(seal(stamp({**body, "id": "a4"}, NOW - 6000), KEY), (FOLLOWER_IP, PORT), to=to)  # stale
    net.inject(seal(stamp({**body, "type": "mode_go", "id": "a5"}, NOW), KEY), (FOLLOWER_IP, PORT), to=to)  # unknown
    for odd in ({"on": "yes"}, {"desk": 1}, {"mode": "party"}, {"id": ["x"]}, {"id": ""}):
        net.inject(seal(stamp({**body, "id": "a6", **odd}, NOW), KEY), (FOLLOWER_IP, PORT), to=to)
    net.inject(seal(stamp({"type": "mode_ok", "re": ["x"]}, NOW), KEY), (FOLLOWER_IP, PORT), to=to)
    await asyncio.sleep(0.02)
    assert leader.sets == [] and leader.stops == 0 and net.sent == []


async def test_a_second_new_on_within_300_ms_is_ignored():
    now = [NOW]
    net, leader, _ = await pair(clock=lambda: now[0])
    body = {"type": "mode_set", "mode": "game", "on": True, "desk": True}
    for mid, at in (("b1", NOW), ("b2", NOW + MIN_SET_MS - 1), ("b3", NOW + MIN_SET_MS + 1)):
        now[0] = at
        net.inject(seal(stamp({**body, "id": mid}, at), KEY), (FOLLOWER_IP, PORT), to=(LEADER_IP, PORT))
    await settle(lambda: len(leader.sets) == 2)
    await asyncio.sleep(0.02)
    assert len(leader.sets) == 2


async def test_a_stop_reaches_the_desk_owner_and_says_what_happened():
    net, leader, follower = await pair()
    follower.peer.send_set(True, True)
    await settle(lambda: leader.sets)
    assert await follower.peer.send_stop() is True and leader.stops == 1
    leader.stopped = None  # the desk wasn't moving for game mode there
    assert await follower.peer.send_stop() is None


async def test_no_stop_is_sent_when_game_mode_never_went_on():
    net, _, follower = await pair()
    assert await follower.peer.send_stop() is None and net.sent == []


async def test_a_stop_with_no_answer_is_false_within_half_a_second():
    net, leader, follower = await pair()
    follower.peer.send_set(True, True)
    await settle(lambda: leader.sets)
    await leader.peer.close()  # its ARVEX closed: the port is gone
    loop = asyncio.get_running_loop()
    began = loop.time()
    assert await follower.peer.send_stop() is False
    assert loop.time() - began < 0.7


async def test_a_link_that_is_down_sends_nothing_and_says_so(caplog):
    caplog.set_level(logging.INFO, "arvex.game_mode")
    net = FakeNet()
    net.refuse = True  # ARVEX_SHOW_BIND isn't this PC's address
    side = Side(net, FOLLOWER)
    assert await side.peer.start() is False
    side.peer.send_set(True, True)
    assert await side.peer.send_stop() is None  # no desk move was ever asked for over there
    assert net.sent == [] and "wasn't reached" in caplog.text


async def test_a_stop_after_an_on_without_a_desk_move_asks_nothing():
    net, leader, follower = await pair()
    follower.peer.send_set(True, False)  # the voice lock refused, or game mode was already on
    await settle(lambda: leader.sets)
    assert await follower.peer.send_stop() is None and await leader.peer.send_stop() is None
    assert "mode_stop" not in net.types_to(LEADER_IP) + net.types_to(FOLLOWER_IP)


async def test_an_inbox_that_couldnt_open_at_sign_in_opens_later_and_hears_the_other_pc(monkeypatch):
    monkeypatch.setattr(_mode_link, "RETRY_S", (0.01,))
    net = FakeNet()
    net.refuse = True  # ARVEX started before Tailscale had its 100.x address
    leader = Side(net, LEADER)
    job = asyncio.create_task(leader.peer.keep_open())
    await settle(lambda: len(net.binds) >= 3)
    assert not leader.inbox.listening
    net.refuse = False
    await asyncio.wait_for(job, 1.0)  # a regression fails the test instead of hanging it (#2205)
    follower = Side(net, FOLLOWER)
    assert await follower.peer.start()
    follower.peer.send_set(True, True)
    await settle(lambda: leader.sets == [(True, True)])


async def test_closing_stops_the_retries(monkeypatch):
    monkeypatch.setattr(_mode_link, "RETRY_S", (0.01,))
    net = FakeNet()
    net.refuse = True
    side = Side(net, LEADER)
    job = asyncio.create_task(side.peer.keep_open())
    await settle(lambda: net.binds)
    binds = len(net.binds)  # a Windows sleep can be 15 ms, so a retry may already have run: count from here (#2205)
    await side.peer.close()
    await asyncio.wait_for(job, 1.0)  # the retries stopped: a loop that kept trying would time out here
    # On 3.10/3.11 wait_for runs the bind in its own task, so one attempt begun before the close may land after it
    assert len(net.binds) <= binds + 1 and not side.inbox.listening


async def test_no_answer_is_logged_as_not_reached(caplog):
    caplog.set_level(logging.INFO, "arvex.game_mode")
    net = FakeNet()
    side = Side(net, FOLLOWER)
    await side.peer.start()
    side.peer.send_set(True, True)
    await settle(lambda: "wasn't reached" in caplog.text, timeout=2.0)


async def test_the_answer_is_logged_with_the_other_pcs_time(caplog):
    caplog.set_level(logging.INFO, "arvex.game_mode")
    _, leader, follower = await pair()
    follower.peer.send_set(True, True)
    await settle(lambda: "on the other laptop: 3 screens black" in caplog.text)
    assert KEY.decode() not in caplog.text


def test_the_room_show_and_game_mode_share_one_inbox():
    assert shared_inbox(FOLLOWER) is shared_inbox(FOLLOWER) and shared_inbox(LEADER) is not shared_inbox(FOLLOWER)


async def test_close_lets_the_port_go_unless_the_show_still_holds_it():
    net, leader, follower = await pair()
    await follower.inbox.hold("show")
    await follower.peer.close()
    assert (FOLLOWER_IP, PORT) in net.bound  # the wake show still listens
    follower.inbox.release("show")
    await leader.peer.close()
    assert net.bound == {}
