"""The room show (#1719): wake and sleep sequencing, the route check, solo play and failures. Fakes only."""

import asyncio
import hashlib

from arvex.skills._show_link import SHA_RE, PeerCheck, compare_route, follower_may_play, hello, route_sha256
from arvex.skills._show_room import START_IN_MS, NoDesk, NoScreens, RoomShow, ShowSettings, room_show_of

from .show_link_helpers import wait_for

SHA_A = hashlib.sha256(b"route a").hexdigest()
SHA_B = hashlib.sha256(b"route b").hexdigest()


class FakeScreens:
    available = True

    def __init__(self, check: PeerCheck | Exception | None = None, hang: str = "") -> None:
        self.check, self.hang, self.plays = check or PeerCheck(True, ""), hang, []

    async def peer_check(self, timeout: float = 0.8) -> PeerCheck:
        if self.hang == "check":
            await asyncio.sleep(3600)
        if isinstance(self.check, Exception):
            raise self.check
        return self.check

    in_play = False

    async def play(self, show, start_in_ms, solo) -> float:
        self.in_play = True
        if self.hang == "play":
            await asyncio.sleep(3600)
        self.plays.append((show, start_in_ms, solo))
        self.playing = True
        return 5.0

    playing, stops = False, 0

    async def stop(self) -> None:
        self.stops += 1
        self.playing = False

    def busy(self) -> bool:
        return self.playing


class FakeLights:
    def __init__(self, fail: bool = False, hang: str = "") -> None:
        self.scenes, self.fail, self.hang, self.cancelled, self.started = [], fail, hang, [], []

    async def scene(self, name) -> None:
        self.started.append(name)
        if self.fail:
            raise OSError("down")
        if name == self.hang:
            try:
                await asyncio.sleep(3600)
            except asyncio.CancelledError:
                self.cancelled.append(name)
                raise
        self.scenes.append(name)


class FakeDesk:
    def __init__(self, hang: bool = False) -> None:
        self.moves, self.halts, self.hang, self.moving = [], 0, hang, False

    async def move(self, show) -> None:
        self.moves.append(show)
        self.moving = True
        try:
            if self.hang:
                await asyncio.sleep(3600)
        finally:
            self.moving = False

    async def halt(self) -> bool:
        self.halts += 1
        return True

    def busy(self) -> bool:
        return self.moving


def make(screens=None, lights=None, desk=None, scenes=True, desk_on=False):
    pushed: list[str] = []

    async def push(text: str) -> None:
        pushed.append(text)

    screens, lights, desk = screens or FakeScreens(), lights or FakeLights(), desk or FakeDesk()
    settings = ShowSettings(scenes=scenes, desk=desk_on)
    return RoomShow(screens, lights, desk, settings, push), screens, lights, desk, pushed


async def test_wake_plays_the_lights_and_the_screens_together():
    show, screens, lights, _, pushed = make()
    await show.wake("start")
    assert lights.scenes == ["wake"]
    assert screens.plays == [("wake", START_IN_MS, False)]
    assert pushed == []


async def test_sleep_plays_the_lights_and_no_sand():
    show, screens, lights, _, _ = make()
    await show.sleep()
    assert lights.scenes == ["sleep"] and screens.plays == []  # Dilshan, 24 Nov: no sand going back


async def test_the_show_is_off_by_default_and_does_nothing():
    show, screens, lights, _, _ = make(scenes=False)
    assert show.wake("start") is None and show.sleep() is None
    assert lights.scenes == [] and screens.plays == []
    assert ShowSettings() == ShowSettings(scenes=False, desk=False)


async def test_wake_returns_at_once_the_show_runs_alongside():
    show, screens, _, _, _ = make(FakeScreens(hang="play"))
    task = show.wake("wake")
    assert task is not None and not task.done()  # create_task only: the caller is never held up
    await show.stop()
    assert task.cancelled() or task.done()


async def test_mismatched_route_plays_solo_and_pushes():
    show, screens, _, _, pushed = make(FakeScreens(PeerCheck(False, "route mismatch on DILSHAN")))
    await show.wake("wake")
    assert screens.plays == [("wake", START_IN_MS, True)]
    assert pushed == ["route mismatch on DILSHAN"]


async def test_unreachable_follower_plays_solo():
    show, screens, _, _, pushed = make(FakeScreens(ConnectionError("no route")))
    await show.wake("wake")
    assert screens.plays == [("wake", START_IN_MS, True)]
    assert pushed == ["follower unreachable"]


async def test_a_follower_that_never_answers_is_given_up_on_within_two_seconds():
    show, screens, _, _, pushed = make(FakeScreens(hang="check"))
    await asyncio.wait_for(show.wake("start"), 2.0)
    assert screens.plays == [("wake", START_IN_MS, True)]
    assert pushed == ["follower unreachable"]


async def test_failing_lights_do_not_stop_the_screens():
    show, screens, _, _, _ = make(lights=FakeLights(fail=True))
    await show.wake("wake")
    assert screens.plays == [("wake", START_IN_MS, False)]


async def test_failing_push_does_not_stop_the_show():
    async def push(text: str) -> None:
        raise OSError("down")

    screens = FakeScreens(PeerCheck(False, "route mismatch on DILSHAN"))
    show = RoomShow(screens, FakeLights(), FakeDesk(), ShowSettings(scenes=True), push)
    await show.wake("wake")
    assert screens.plays == [("wake", START_IN_MS, True)]


async def test_no_screen_runner_means_lights_only_and_the_old_sand_stays():
    show, _, lights, _, pushed = make(NoScreens())
    await show.wake("wake")
    assert lights.scenes == ["wake"] and pushed == []
    assert show.replaces_side_screens is False


async def test_a_real_runner_replaces_the_side_screen_sand_only_when_on():
    assert make()[0].replaces_side_screens is True
    assert make(scenes=False)[0].replaces_side_screens is False


async def test_wake_during_sleep_replaces_the_sleep_show():
    show, screens, lights, _, _ = make(FakeScreens(hang="play"))
    first = show.sleep()
    await wait_for(lambda: lights.started)
    screens.hang = ""
    await show.wake("wake")
    assert first.cancelled() or first.done()
    assert screens.plays == [("wake", START_IN_MS, False)]


async def test_a_new_show_stops_the_old_lights_at_once_so_scenes_never_overlap():
    show, screens, lights, _, _ = make(FakeScreens(hang="play"), FakeLights(hang="wake"))
    first = show.wake("wake")
    await wait_for(lambda: lights.started == ["wake"] and screens.in_play)  # both still playing
    show.sleep()
    await asyncio.wait_for(asyncio.gather(first, return_exceptions=True), 1.0)  # not after the 3 s lights cap
    assert first.cancelled() and lights.cancelled == ["wake"]
    await wait_for(lambda: lights.scenes == ["sleep"])
    await show.stop()


class CancelLosingScreens(FakeScreens):
    """The route check finishes as the cancel lands, so the cancel is lost (as wait_for can do before 3.12)."""

    checking = False

    async def peer_check(self, timeout: float = 0.8) -> PeerCheck:
        self.checking = True
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            pass
        return self.check


async def test_a_replaced_show_that_lost_its_cancel_still_does_not_play():
    screens = CancelLosingScreens()
    show, _, lights, _, pushed = make(screens, FakeLights(hang="sleep"))
    first = show.sleep()
    await wait_for(lambda: lights.started == ["sleep"] or screens.checking)  # the sleep show is under way
    screens.peer_check = FakeScreens.peer_check.__get__(screens)  # the new show's check answers at once
    await show.wake("wake")
    await asyncio.wait_for(asyncio.gather(first, return_exceptions=True), 1.0)
    assert screens.plays == [("wake", START_IN_MS, False)] and pushed == []
    assert lights.cancelled == ["sleep"] and lights.scenes == ["wake"]


def test_room_show_of_finds_the_running_skill_only():
    show = make()[0]

    class Skill:
        name = "room_show"

    holder = Skill()
    assert room_show_of([holder]) is None  # no show behind it
    holder.show = show
    assert room_show_of([object(), holder]) is show
    assert room_show_of([]) is None and room_show_of(None) is None
    assert NoDesk().busy() is False


def test_compare_route_accepts_only_a_matching_hello_ok():
    assert hello(SHA_A, "2.1")["type"] == "show_hello"
    ok = {"type": "show_hello_ok", "sha256": SHA_A, "runner": "2.1"}
    assert compare_route(SHA_A, "2.1", ok) == PeerCheck(True, "")
    assert compare_route(SHA_A, "2.1", {**ok, "sha256": SHA_B}) == PeerCheck(False, "route mismatch on DILSHAN")
    assert compare_route(SHA_A, "2.1", {**ok, "runner": "2.0"}).ok is False
    for bad in (None, "x", {}, {**ok, "type": "show_hello"}, {**ok, "sha256": "zz"}, {**ok, "runner": 2}):
        assert compare_route(SHA_A, "2.1", bad) == PeerCheck(False, "follower unreachable")


def test_follower_refuses_play_without_a_matching_hello():
    assert follower_may_play(SHA_A, SHA_A) is True
    assert follower_may_play(None, SHA_A) is False
    assert follower_may_play(SHA_B, SHA_A) is False
    assert follower_may_play(None, None) is False


def test_route_sha256_hashes_screens_and_shows_only():
    route = {"screens": [{"id": "LAP", "x": 0}], "shows": {"wake": {"path": [{"pts": [[0, 1], [1, 0]]}]}}}
    sha = route_sha256(route)
    assert SHA_RE.fullmatch(sha)
    with_private = {**route, "follower_ip": "100.64.0.9", "wled": ["10.0.0.5", 21324], "port": 21400}
    assert route_sha256(with_private) == sha  # a PC's own addresses never make the route look different
    assert route_sha256(dict(reversed(list(route.items())))) == sha  # key order doesn't matter
    moved = {**route, "shows": {"wake": {"path": [{"pts": [[0, 1], [1, 0.5]]}]}}}
    assert route_sha256(moved) != sha  # one path point moved: a different route
