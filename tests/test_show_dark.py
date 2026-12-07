"""The dark start of the wake show on the follower: which leader messages black the screens, and that the black always
comes down again. Fake helper, processes and monitors: no window, socket or desk."""

import asyncio
import os

import pytest

from arvex.skills import _show_dark, _show_follow, _show_screens, _start_black
from arvex.skills._show_dark import ShowDark, route_rects
from arvex.skills._show_follow import ShowFollower
from arvex.skills._show_link import RUNNER, route_sha256
from arvex.skills._show_screens import SandScreens
from arvex.skills._show_wire import TYPES, stamp

from .test_sand_route import DILSHAN
from .test_show_screens import Spawner

NOW = 1_700_000_000_000
RECTS = [(0, 0, 10, 10), (10, 0, 10, 10)]


class FakeBlack:
    available = True

    def __init__(self, hide_s=0.0):
        self.up, self.calls, self.fades, self.hide_s = [], [], [], hide_s

    async def show(self, rects, fade_ms=0):
        self.calls.append("show")
        self.fades.append(fade_ms)
        self.up = list(rects)
        return len(rects)

    async def hide(self):
        await asyncio.sleep(self.hide_s)
        self.calls.append("hide")
        self.up = []
        return True

    async def close(self):
        self.calls.append("close")


@pytest.fixture(autouse=True)
def _quick(monkeypatch, tmp_path):
    monkeypatch.setattr(_start_black, "stop_file", lambda: tmp_path / "stop")
    monkeypatch.setattr(_show_screens, "_has_tkinter", lambda: True)
    monkeypatch.setattr(_show_follow, "UNDARK_S", 0.05)
    monkeypatch.setattr(_show_follow, "arvex_windows", lambda: [1])
    monkeypatch.setattr(_show_follow, "WINDOWS_POLL_S", 0.01)
    for key in [k for k in os.environ if k.startswith("ARVEX_")]:
        monkeypatch.delenv(key)


def make(on=True, black=None, rects=RECTS):
    black = black or FakeBlack()
    sand = SandScreens(spawn=Spawner(), monitors=lambda: DILSHAN, windows=True, host="dilshan")
    return ShowFollower(sand, route_sha256(sand.cfg), lambda: on, None, ShowDark(black, lambda: rects)), black


def hello(f, now=NOW):
    msg = stamp({"type": "show_hello", "sha256": f.sha, "runner": RUNNER}, now)
    f.on_packet(msg, now)
    return msg["nonce"]


def dark(f, re=None, dark_id="d1", max_ms=60000, now=NOW):
    f.on_packet(stamp({"type": "show_dark", "re": re or hello(f), "id": dark_id, "max_ms": max_ms}, now), now)


def undark(f, dark_id="d1"):
    f.on_packet(stamp({"type": "show_undark", "id": dark_id}, NOW), NOW)


def play(f, start=0, play_id="p1"):
    f.on_packet(stamp({"type": "show_play", "re": hello(f), "id": play_id, "show": "wake", "start_in_ms": start},
                      NOW), NOW)


async def until(check):
    async def poll():
        while not check():
            await asyncio.sleep(0.01)

    await asyncio.wait_for(poll(), 3)  # asyncio.timeout needs Python 3.11


def test_the_link_knows_both_messages():
    assert {"show_dark", "show_undark", "show_sleep"} <= TYPES


def test_every_route_screen_of_this_pc_goes_black():
    assert len(route_rects(host="dilshan", monitors=lambda: DILSHAN)) == 4


async def test_dark_then_undark_then_play_stays_black_until_the_sand_starts():
    f, black = make()
    dark(f)
    await until(lambda: black.up == RECTS)
    undark(f)
    undark(f)  # the second copy
    play(f, start=200)
    await asyncio.sleep(0.12)
    assert black.up == RECTS  # past UNDARK_S, and the sand hasn't started
    await until(lambda: not black.up)
    assert black.calls == ["show", "hide"]
    await f.close()


async def test_the_black_waits_for_arvexs_own_windows(monkeypatch):
    up = []
    monkeypatch.setattr(_show_follow, "arvex_windows", lambda: up)
    f, black = make()
    dark(f)
    await until(lambda: black.up)
    play(f)
    await asyncio.sleep(0.3)
    assert black.up  # the windows are still opening
    up.append(1)
    await until(lambda: not black.up)


async def test_the_black_lifts_anyway_when_no_window_comes(monkeypatch):
    monkeypatch.setattr(_show_follow, "arvex_windows", lambda: [])
    monkeypatch.setattr(_show_follow, "WINDOWS_S", 0.2)
    f, black = make()
    dark(f)
    await until(lambda: black.up)
    play(f)
    await until(lambda: not black.up)


async def test_hello_says_ready_only_once_the_windows_have_been_up_a_while(monkeypatch):
    up, now = [], [100.0]
    monkeypatch.setattr(_show_follow, "arvex_windows", lambda: up)
    monkeypatch.setattr(_show_follow.time, "monotonic", lambda: now[0])
    f, _ = make()
    assert f._ready() is False
    up.append(1)
    assert f._ready() is False
    now[0] += 3.1
    assert f._ready() is True
    up.clear()
    assert f._ready() is False
    up.append(1)
    assert f._ready() is False  # opened again: it waits again


def asleep(f, dark_id="s1", **more):
    f.on_packet(stamp({"type": "show_sleep", "re": hello(f), "id": dark_id, **more}, NOW), NOW)


@pytest.fixture
def presses(monkeypatch):
    used = []
    monkeypatch.setattr(_show_dark, "used_since", lambda when: bool(used))
    monkeypatch.setattr(_show_dark, "USE_GRACE_S", 0.0)
    monkeypatch.setattr(_show_dark, "USE_POLL_S", 0.01)
    return used


async def test_a_sleep_stays_black_until_a_key_or_click(presses):
    f, black = make()
    asleep(f)
    await until(lambda: black.up)
    asleep(f)  # the second copy
    await asyncio.sleep(0.2)
    assert black.up and black.calls == ["show"]
    presses.append(1)
    await until(lambda: not black.up)
    asleep(f)  # a late copy never blacks again
    await asyncio.sleep(0.1)
    assert not black.up


@pytest.mark.parametrize(("sent", "used"), [({}, 6000), ({"fade_ms": 3000}, 3000), ({"fade_ms": 0}, 0),
                                            ({"fade_ms": 20001}, 6000), ({"fade_ms": True}, 6000)])
async def test_a_sleep_fades_slowly(presses, sent, used):
    f, black = make()
    asleep(f, **sent)
    await until(lambda: black.up)
    assert black.fades == [used]
    await f.close()


async def test_a_sleep_goes_over_into_the_dark_wake_with_no_flash(presses):
    f, black = make()
    asleep(f)
    await until(lambda: black.up)
    dark(f)
    await until(lambda: black.calls.count("show") == 2)
    assert "hide" not in black.calls and black.fades[1] == 0
    play(f)
    await until(lambda: not black.up)


@pytest.mark.parametrize("how", ["play", "stop", "close"])
async def test_what_ends_a_sleep(presses, how):
    f, black = make()
    asleep(f)
    await until(lambda: black.up)
    f.on_packet(stamp({"type": "show_stop", "id": "other"}, NOW), NOW)
    await asyncio.sleep(0.05)
    assert black.up
    if how == "play":
        play(f)
    elif how == "stop":
        f.on_packet(stamp({"type": "show_stop", "id": "s1"}, NOW), NOW)
    else:
        await f.close()
    await until(lambda: not black.up)


async def test_ready_needs_a_window_on_every_route_screen(monkeypatch):
    up, now = [1], [100.0]
    monkeypatch.setattr(_show_follow, "arvex_windows", lambda: up)
    monkeypatch.setattr(_show_follow.time, "monotonic", lambda: now[0])
    f, _ = make()
    f._wanted = lambda: 2
    f._ready()
    now[0] += 10
    assert f._ready() is False  # one of two
    up.append(2)
    assert f._ready() is False
    now[0] += 3.1
    assert f._ready() is True


async def test_undark_without_a_play_brings_the_screens_back():
    f, black = make()
    dark(f)
    await until(lambda: black.up)
    undark(f, "someone-else")
    await asyncio.sleep(0.1)
    assert black.up
    undark(f)
    await until(lambda: not black.up)
    dark(f)  # a late copy of the same dark
    await asyncio.sleep(0.05)
    assert not black.up


async def test_the_black_from_the_click_ends_once_the_dark_or_the_sand_covers_the_screens(tmp_path):
    f, black = make()
    dark(f)
    await until((tmp_path / "stop").exists)
    assert black.up
    (tmp_path / "stop").unlink()
    await f.close()
    g, _ = make()
    play(g)  # no dark before it
    await until((tmp_path / "stop").exists)
    await g.close()


async def test_a_dark_that_didnt_cover_every_screen_keeps_the_click_black(tmp_path):
    f, black = make()

    async def none(_rects, _fade=0):
        return 0

    black.show = none
    dark(f)
    await asyncio.sleep(0.1)
    assert not (tmp_path / "stop").exists()
    await f.close()


async def test_the_black_ends_by_itself():
    f, black = make()
    f.dark._sleep = lambda s: asyncio.sleep(s / 100)
    dark(f, max_ms=1000)
    await until(lambda: black.calls == ["show", "hide"])


async def test_a_failing_sand_brings_the_screens_back():
    f, black = make()

    async def boom(*_a):
        raise RuntimeError("no sand")

    f.screens.play = boom
    dark(f)
    await until(lambda: black.up)
    play(f)
    await until(lambda: not black.up)


async def test_closing_and_a_cancelled_lift_bring_the_screens_back():
    f, black = make(black=FakeBlack(hide_s=0.05))
    dark(f)
    await until(lambda: black.up)
    lift = asyncio.create_task(f.dark.lift())
    await asyncio.sleep(0.01)
    lift.cancel()
    await until(lambda: not black.up)
    dark(f, dark_id="d2")
    await until(lambda: black.up)
    await f.close()
    assert not black.up
    await f.dark.close()
    assert black.calls[-1] == "close"


@pytest.mark.parametrize("case", ["off", "game mode", "no hello", "old hello", "short", "long", "bool", "bad id"])
async def test_a_dark_that_is_not_allowed_is_refused(case):
    f, black = make(on=case != "off")
    f.mode_active = lambda: case == "game mode"
    dark(f, re="x" if case == "no hello" else hello(f),
         now=NOW + 5001 if case == "old hello" else NOW, dark_id="d" * 33 if case == "bad id" else "d1",
         max_ms={"short": 999, "long": 90001, "bool": True}.get(case, 60000))
    await asyncio.sleep(0.05)
    assert black.calls == []


async def test_a_new_dark_replaces_the_old_and_no_screen_means_no_black():
    f, black = make()
    dark(f)
    await until(lambda: black.up)
    dark(f, dark_id="d2")
    await until(lambda: black.calls.count("show") == 2)
    assert black.up == RECTS
    await f.close()
    g, none = make(rects=[])
    dark(g)
    await asyncio.sleep(0.05)
    assert none.calls == []
