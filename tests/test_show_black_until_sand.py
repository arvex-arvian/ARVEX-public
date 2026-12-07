"""The side screens stay black from the dark start until the sand (#2010): no landscape flashes as the black lifts."""

import asyncio
from types import SimpleNamespace

from arvex.hub import UIHub
from arvex.skills import _show_dark, _start_black
from arvex.skills._show_dark import ShowDark
from arvex.skills.room_show import RoomShowSkill

from .test_room_show import FakeScreens, make
from .test_show_dark import until


class Black:
    def __init__(self, order):
        self.order = order

    async def show(self, rects, fade_ms=0):
        self.order.append("show")
        return len(rects)

    async def hide(self):
        self.order.append("hide")
        return True


async def test_a_wake_holds_the_screens_black_until_its_end():
    show, _, _, _, _ = make()
    held = []
    show.hold = held.append
    await show.wake("wake")
    assert held == [True, False]


async def test_a_stop_and_a_failing_sand_let_the_screens_go():
    show, _, _, _, _ = make(FakeScreens(hang="play"))
    held = []
    show.hold = held.append
    show.wake("wake")
    await asyncio.sleep(0)
    await show.stop()
    assert held[0] is True and held[-1] is False


async def test_a_sleep_and_game_mode_hold_nothing():
    show, _, _, _, _ = make()
    held = []
    show.hold = held.append
    await show.sleep()
    show.mode_active = lambda: True
    await show.wake("wake")
    assert True not in held


async def test_the_followers_black_holds_its_screens_and_lets_go(monkeypatch, tmp_path):
    monkeypatch.setattr(_start_black, "stop_file", lambda: tmp_path / "stop")
    monkeypatch.setattr(_show_dark, "used_since", lambda when: False)
    monkeypatch.setattr(_show_dark, "USE_GRACE_S", 0.0)
    monkeypatch.setattr(_show_dark, "USE_POLL_S", 0.01)
    for max_ms, fade in ((5000, 0), (None, 100)):
        order = []

        dark = ShowDark(Black(order), lambda: [(0, 0, 1, 1)], hold=order.append)
        dark.start(max_ms, fade)
        await until(lambda order=order: True in order)
        assert order[:2] == ["show", True]
        await dark.lift()
        assert order[-2:] == [False, "hide"]


def test_the_sand_and_the_end_of_the_hold_reach_the_pages_together():
    skill, hub = RoomShowSkill(), UIHub()
    skill._ctx = SimpleNamespace(hub=hub)
    skill._hold_black(True)
    assert hub.sand_hold and hub.sand is None
