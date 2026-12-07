"""Game mode from either laptop (#1944 part 2): DILSHAN (follower, no desk bridge) and PRIVATE (leader, the desk's
USB bridge) on one fake network. Whichever PC hears it, both PCs' screens go black, only PRIVATE taps the desk, only
the hearing PC speaks, nothing is sent back, and a stop on DILSHAN stops PRIVATE's desk. No real socket."""

import asyncio
from types import SimpleNamespace

import pytest

from arvex.skills import _show_udp
from arvex.skills.desk import STOPPED

from .game_mode_fakes import build, say, settle
from .show_link_helpers import FOLLOWER_IP, LEADER_IP, PORT, FakeNet
from .test_game_mode import DILSHAN_BLACK, WAKE_THEN_M2
from .test_sand_route import PRIVATE

KEY = "q" * 40
PRIVATE_BLACK = sorted([(0, 0, 1920, 1080), (-1080, -1480, 1080, 2560)])  # LAP LEN


def env(monkeypatch, role, bind, peer):
    for name, value in {"ARVEX_SHOW_ROLE": role, "ARVEX_SHOW_BIND": bind, "ARVEX_SHOW_PEER": peer,
                        "ARVEX_SHOW_KEY": KEY, "ARVEX_SHOW_PORT": str(PORT)}.items():
        monkeypatch.setenv(name, value)


@pytest.fixture
def net(monkeypatch):
    fake = FakeNet()
    monkeypatch.setattr(_show_udp, "udp_endpoint", fake.endpoint)
    return fake


async def pcs(monkeypatch, net, **dilshan):
    env(monkeypatch, "follower", FOLLOWER_IP, LEADER_IP)
    d = build(url=False, **dilshan)  # DILSHAN: no ARVEX_DESK_URL
    env(monkeypatch, "leader", LEADER_IP, FOLLOWER_IP)
    p = build(monitors=PRIVATE)
    await settle(lambda: len(net.bound) == 2)  # both inboxes listen from the start
    return d, p


async def test_said_on_dilshan_blacks_out_both_and_only_private_taps_the_desk(monkeypatch, net):
    d, p = await pcs(monkeypatch, net)
    assert await say(d, "game mode") == "Game mode on."
    await settle(lambda: p.black.shows == [PRIVATE_BLACK] and p.bridge.presses == [("m2", 500)])
    assert d.black.shows == [DILSHAN_BLACK] and d.bridge.presses == [] and p.game.active()
    p.gap.open()
    await settle(lambda: p.bridge.presses == WAKE_THEN_M2)


async def test_said_on_private_blacks_out_dilshan_too(monkeypatch, net):
    d, p = await pcs(monkeypatch, net)
    assert await say(p, "PS5 mode") == "Game mode on."
    await settle(lambda: d.black.shows == [DILSHAN_BLACK])
    await settle(lambda: p.bridge.presses == [("m2", 500)])
    assert d.bridge.presses == []


async def test_off_on_either_pc_restores_both_and_the_desk_stays(monkeypatch, net):
    d, p = await pcs(monkeypatch, net)
    p.gap.open()
    for hears, other in ((d, p), (p, d), (d, p)):
        await say(hears, "game mode")
        await settle(lambda o=other: o.game.active())
        await asyncio.sleep(0.35)  # a new on or off sooner than 300 ms is ignored
        assert await say(hears, "game mode off") == "Game mode off."
        await settle(lambda o=other, h=hears: not o.game.active() and o.black.hides == h.black.hides)
        await asyncio.sleep(0.35)
    assert p.bridge.presses == WAKE_THEN_M2 * 3 and p.bridge.stops == 0


async def test_on_while_already_on_adds_no_taps_or_windows_on_the_other_pc(monkeypatch, net):
    d, p = await pcs(monkeypatch, net)
    p.gap.open()
    await say(d, "game mode")
    await settle(lambda: p.bridge.presses == WAKE_THEN_M2)
    await asyncio.sleep(2.1)  # past the quiet time, so DILSHAN tells PRIVATE again
    assert await say(d, "game mode") == "Game mode on."
    await settle(lambda: len(p.black.shows) == 2)
    await asyncio.sleep(0.05)
    assert p.bridge.presses == WAKE_THEN_M2 and p.black.shows == [PRIVATE_BLACK] * 2


async def test_both_mics_hearing_it_send_it_once(monkeypatch, net):
    d, p = await pcs(monkeypatch, net)
    await say(p, "game mode")
    await settle(lambda: d.game.active())
    assert await say(d, "game mode") == ""  # DILSHAN's mic heard the same words: only PRIVATE speaks
    await asyncio.sleep(0.35)
    assert net.types_to(LEADER_IP) == ["mode_ok"] and len(p.black.shows) == 1 and d.game.active()
    await say(p, "game mode off")
    await settle(lambda: not d.game.active())
    assert await say(d, "game mode off") == ""  # not "Game mode is already off." just after "Game mode off."
    await asyncio.sleep(0.2)
    assert net.types_to(LEADER_IP) == ["mode_ok", "mode_ok"]


async def test_off_is_sent_even_when_already_off_here_and_the_other_pc_ends(monkeypatch, net):
    d, p = await pcs(monkeypatch, net)
    await say(p, "game mode")
    await settle(lambda: d.game.active())
    await asyncio.sleep(0.2)  # both copies are in
    await d.game.close()  # DILSHAN's ARVEX restarted: off there, PRIVATE still black
    env(monkeypatch, "follower", FOLLOWER_IP, LEADER_IP)
    d2 = build(url=False)
    await settle(lambda: len(net.bound) == 2)
    await asyncio.sleep(0.35)
    assert await say(d2, "game mode off") == "Game mode is already off."
    await settle(lambda: not p.game.active() and p.black.hides == 1)


async def test_off_when_both_are_off_does_nothing_on_the_other_pc(monkeypatch, net):
    d, p = await pcs(monkeypatch, net)
    assert await say(d, "game mode off") == "Game mode is already off."
    await asyncio.sleep(0.2)
    assert p.black.hides == 0 and p.black.shows == []


async def test_a_stop_on_dilshan_in_the_gap_stops_privates_desk(monkeypatch, net):
    d, p = await pcs(monkeypatch, net)
    await say(d, "game mode")
    await settle(lambda: p.bridge.presses == [("m2", 500)] and p.gap.asked)
    assert await d.game.stop_now("stop") == STOPPED
    p.gap.open()
    await asyncio.sleep(0.05)
    assert p.bridge.presses == [("m2", 500)] and p.bridge.stops == 1 and d.black.hides == 0


async def test_a_voice_the_lock_refused_never_taps_the_other_pcs_desk(monkeypatch, net):
    d, p = await pcs(monkeypatch, net, voice_lock="actions",
                     speaker=SimpleNamespace(trigger="wake", verdict="no"))
    assert await say(d, "game mode") == "Game mode on."
    await settle(lambda: p.black.shows == [PRIVATE_BLACK])
    await asyncio.sleep(0.05)
    assert p.bridge.presses == []


async def test_a_phone_ask_is_never_forwarded(monkeypatch, net):
    d, p = await pcs(monkeypatch, net)
    d.ctx.speaker = SimpleNamespace(trigger="remote", verdict="match")
    await say(d, "game mode")
    await asyncio.sleep(0.2)
    assert net.sent == [] and p.black.shows == [] and p.bridge.presses == []


async def test_with_the_other_pc_gone_this_pc_still_plays_its_half(monkeypatch, net):
    d, p = await pcs(monkeypatch, net)
    await p.game.close()
    assert await say(d, "game mode") == "Game mode on."
    assert d.black.shows == [DILSHAN_BLACK]


async def test_both_pcs_false_or_no_link_means_this_pc_alone(monkeypatch, net, tmp_path):
    d = build(url=False)  # no ARVEX_SHOW_ROLE: no socket at all
    assert await say(d, "game mode") == "Game mode on."
    await asyncio.sleep(0.02)
    assert net.binds == [] and net.sent == []
