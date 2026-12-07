"""Is the other laptop's ARVEX there? (#1996): the leader pings the follower over the show's signed link and the
follower answers, and a follower counts the leader's packets because it can't ask. A ping never spoils a show about
to play. A fake network: no real socket."""

from arvex.skills._show_udp import FollowerLink
from arvex.skills._show_wire import stamp
from arvex.startup.face_peer import HEARD_MS, follower_heard, peer_answers

from .show_link_helpers import FOLLOWER, LEADER, LEADER_IP, FakeNet, follower_idle, wait_for
from .test_show_follow import NOW, _tkinter_found, hello, make, play  # noqa: F401 - its fixture runs here too


async def listening(net, f):
    link = FollowerLink(FOLLOWER, f.on_packet, endpoint=net.endpoint)
    assert await link.open()
    return link


async def test_the_follower_answers_the_leaders_ping_and_notes_it_heard_the_leader():
    net, (f, _, _) = FakeNet(), make()
    link = await listening(net, f)
    assert f.heard_ms is None and not follower_heard(f)
    assert await peer_answers(LEADER, 0.2, net.endpoint)
    assert net.types_to(LEADER_IP) == ["show_pong"] and follower_heard(f)
    assert list(net.bound) == [(FOLLOWER.bind, FOLLOWER.port)]  # the leader kept no port open
    link.close()
    await f.close()


async def test_no_follower_listening_means_no_answer():
    assert not await peer_answers(LEADER, 0.05, FakeNet().endpoint)


async def test_a_lost_pong_means_no_answer():
    net, (f, _, _) = FakeNet(), make()
    link = await listening(net, f)
    net.drop = 2  # the ping and its pong are lost
    assert not await peer_answers(LEADER, 0.05, net.endpoint)
    link.close()
    await f.close()


async def test_a_bind_address_not_on_this_pc_means_no_answer_not_a_crash():
    net = FakeNet()
    net.refuse = True
    assert not await peer_answers(LEADER, 0.05, net.endpoint)


async def test_a_ping_between_hello_and_play_never_spoils_the_show():
    f, spawn, _ = make()
    msg, _ = hello(f)
    pong = f.on_packet(stamp({"type": "show_ping"}, NOW), NOW)
    assert pong["type"] == "show_pong"
    play(f, msg)
    await wait_for(lambda: len(spawn.argvs) == 1)  # the show still plays (#1956: a wait, not a fixed settle)
    await follower_idle()
    assert len(spawn.argvs) == 1  # and only once
    await f.close()


def test_the_leader_counts_as_there_only_while_its_packets_are_fresh():
    f = make()[0]
    f.on_packet(stamp({"type": "show_ping"}, NOW), NOW)
    assert follower_heard(f, NOW + HEARD_MS)
    assert not follower_heard(f, NOW + HEARD_MS + 1)
    assert not follower_heard(None, NOW)  # this PC can't follow (no sand): nothing is ever heard
