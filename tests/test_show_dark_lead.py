"""The dark start of the wake show (#1996): black and lights off while the desk goes down, then the show. Fakes only."""

import asyncio
from types import SimpleNamespace

from arvex.monitors import Monitor
from arvex.skills._desk_last import save_last
from arvex.skills._sand_route import load_route
from arvex.skills._show_dark_lead import DarkStage, DarkWake, dark_wake
from arvex.skills._show_room import RoomShow, ShowSettings

from .show_link_helpers import FOLLOWER_IP, FakeNet
from .test_room_show import FakeLights, FakeScreens
from .test_show_desk import build
from .test_show_joined import Room

DILSHAN = [Monitor(1, 0, 0, 1920, 1200, primary=True), Monitor(2, 1907, -1707, 3440, 1440),
           Monitor(3, 1920, -267, 3440, 1440), Monitor(4, -13, -1080, 1920, 1080)]


class Black:
    def __init__(self, fail=False):
        self.log, self.fail, self.closed = [], fail, False

    async def show(self, rects):
        if self.fail:
            raise OSError("no helper")
        self.log.append(len(rects))
        return len(rects)

    async def hide(self):
        self.log.append(0)
        return True

    async def close(self):
        self.closed = True

    async def warm(self):
        pass


class Desk:
    """Goes down when `down` is set, then rises. `fail`: unreachable, so the move just ends."""

    def __init__(self, fail=False):
        self.down, self.fail, self.events = asyncio.Event(), fail, []

    async def move(self, show, at_bottom=None):
        self.events.append(show)
        if self.fail:
            return
        await self.down.wait()
        if at_bottom is not None:
            at_bottom()
        self.events.append("up")

    async def halt(self):
        return True

    def busy(self):
        return False


class Peer:
    def __init__(self):
        self.told = []

    async def __call__(self, on):
        self.told.append(on)


def stage(black, max_dark=60.0):
    return DarkStage(load_route(), "dilshan", black, lambda: DILSHAN, max_dark)


def room(desk, black, peer=None):
    lights, screens = FakeLights(), FakeScreens()

    async def off():
        lights.scenes.append("off")

    async def push(text):
        pass

    show = RoomShow(screens, lights, desk, ShowSettings(scenes=True, desk=True), push)
    show.dark = DarkWake(stage(black), peer, off)
    return show, screens, lights


async def settle():
    for _ in range(8):
        await asyncio.sleep(0.01)


async def test_black_and_lights_off_until_the_desk_is_down_then_the_show():
    peer, black, desk = Peer(), Black(), Desk()
    show, screens, lights = room(desk, black, peer)
    task = show.wake("wake")
    await settle()
    assert black.log == [4] and peer.told == [True] and lights.scenes == ["off"] and screens.plays == []
    desk.down.set()
    await task
    assert black.log == [4, 0] and peer.told == [True, False]
    assert lights.scenes == ["off", "wake"] and len(screens.plays) == 1 and desk.events == ["wake", "up"]


async def test_a_desk_that_cant_be_reached_goes_straight_to_the_wake():
    black = Black()
    show, screens, lights = room(Desk(fail=True), black)
    await asyncio.wait_for(show.wake("wake"), 2)
    assert black.log[-1] == 0 and len(screens.plays) == 1 and lights.scenes[-1] == "wake"


async def test_a_wake_that_leaves_the_desk_alone_is_never_dark():
    black = Black()
    show, screens, lights = room(Desk(), black)
    await show.wake("wake", desk=False)
    assert black.log == [] and lights.scenes == ["wake"] and len(screens.plays) == 1


async def test_game_mode_is_never_dark():
    black = Black()
    show, _, lights = room(Desk(), black)
    show.mode_active = lambda: True
    await show.wake("wake")
    assert black.log == [] and lights.scenes == ["wake"]


async def test_a_stop_while_dark_clears_both_pcs_and_plays_nothing():
    peer, black = Peer(), Black()
    show, screens, _ = room(Desk(), black, peer)
    show.wake("wake")
    await settle()
    await show.stop()
    await settle()
    assert black.log[-1] == 0 and peer.told[-1] is False and screens.plays == []


async def test_stopping_only_the_desk_ends_the_dark_and_wakes():
    black = Black()
    show, screens, _ = room(Desk(), black)
    task = show.wake("wake")
    await settle()
    await show.stop_desk()
    await asyncio.wait_for(task, 2)
    assert black.log[-1] == 0 and len(screens.plays) == 1


async def test_the_black_helper_failing_still_wakes():
    desk = Desk()
    desk.down.set()
    show, screens, _ = room(desk, Black(fail=True))
    await asyncio.wait_for(show.wake("wake"), 2)
    assert len(screens.plays) == 1


async def test_a_pc_never_stays_black():
    black = Black()
    await stage(black, max_dark=0.05).on()
    await asyncio.sleep(0.15)
    assert black.log == [4, 0]


async def test_closing_clears_and_ends_the_helper():
    peer, black = Peer(), Black()
    await DarkWake(stage(black), peer, peer).close()
    assert black.closed and peer.told == [False]


def test_a_solo_pc_has_no_dark_start():
    assert dark_wake(SimpleNamespace(cfg=None), None) is None


async def test_the_dark_wake_holds_down_then_taps_m4_once(tmp_path):
    # Dilshan's confirmed test, 24 Nov 2:14pm: DOWN 5 s, about 3 s quiet, one M4: all the way up
    desk, bridge, _ = build()
    desk._last_file = tmp_path / "desk_last.json"
    save_last("m1", desk._last_file)
    at = []
    await desk.move("wake", lambda: at.append(len(bridge.presses)))
    downs = [p for p in bridge.presses if p[0] == "down"]
    assert at == [len(downs)] and downs[0][1] == 500 and all(ms == 2000 for _, ms, _ in downs[1:])
    assert 5 <= 1.8 * len(downs[1:]) < 6.8
    (m4,) = bridge.presses[len(downs):]
    assert m4[:2] == ("m4", 500) and abs(m4[2] - (downs[-1][2] + 2.0) - 3.0) < 0.01


async def test_a_refused_tap_moves_nothing_and_the_wake_goes_on():
    desk, bridge, _ = build()
    bridge.ok, at = False, []
    await desk.move("wake", lambda: at.append(1))
    assert [p[:2] for p in bridge.presses] == [("down", 500)] and at == []


async def test_a_paused_kill_switch_ends_the_hold():
    desk, bridge, _ = build(paused=True)
    await desk.move("wake", lambda: None)
    assert bridge.presses == []


async def test_the_leader_sends_dark_after_a_hello_and_undark_with_its_id():
    async with Room(FakeNet()) as r:
        await r.show.screens.dark(True)
        await r.show.screens.dark(False)
        await r.show.screens.dark(False)  # nothing dark: nothing sent
        await settle()
        assert r.net.types_to(FOLLOWER_IP) == ["show_hello", "show_dark", "show_dark", "show_undark", "show_undark"]
        await r.show.wake("wake")  # the play asks again with its own hello
        await settle()
        assert r.net.types_to(FOLLOWER_IP)[5:] == ["show_hello", "show_play", "show_play"]


async def test_the_desk_waits_for_the_other_pcs_windows_then_lowers():
    answers, desk = iter([False, False, True]), Desk()

    async def ready():
        return next(answers)

    black = Black()
    show, screens, _ = room(desk, black)
    show.dark._ready, show.dark._poll = ready, 0.01
    task = show.wake("wake")
    desk.down.set()
    await asyncio.wait_for(task, 2)
    assert desk.events == ["wake", "up"] and len(screens.plays) == 1


async def test_a_follower_that_is_never_ready_is_given_up_on():
    async def ready():
        return False

    desk = Desk()
    show, screens, _ = room(desk, Black())
    show.dark._ready, show.dark._ready_wait, show.dark._poll = ready, 0.05, 0.01
    desk.down.set()
    await asyncio.wait_for(show.wake("wake"), 2)
    assert desk.events == ["wake", "up"] and len(screens.plays) == 1


async def test_a_stop_while_waiting_for_the_other_pc_never_moves_the_desk():
    async def ready():
        return False

    desk = Desk()
    show, screens, _ = room(desk, Black())
    show.dark._ready, show.dark._poll = ready, 0.01
    show.wake("wake")
    await settle()
    await show.stop()
    await settle()
    assert desk.events == [] and screens.plays == []


async def test_a_silent_follower_counts_as_ready_and_one_without_windows_does_not(monkeypatch):
    monkeypatch.setattr("arvex.skills._show_follow.arvex_windows", lambda: [])
    async with Room(FakeNet(), follow=False) as r:
        assert await r.show.screens.follower_ready() is True
    async with Room(FakeNet()) as r:
        assert await r.show.screens.follower_ready() is False  # its windows aren't up yet


async def test_an_older_follower_that_says_nothing_counts_as_ready():
    async with Room(FakeNet()) as r:
        async def ask(msg, want, timeout):
            return {"re": msg["nonce"]}

        r.show.screens.link.ask = ask
        assert await r.show.screens.follower_ready() is True
