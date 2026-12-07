"""The follower laptop's side of the room show (#1719 part C2): which leader messages play, which are refused, and
that a follower never plays lights or moves the desk. Fake processes and monitors: no window, socket or desk."""

import asyncio
import os
import threading

import pytest

from arvex.skills import _show_screens
from arvex.skills._show_follow import ShowFollower
from arvex.skills._show_link import RUNNER, route_sha256
from arvex.skills._show_room import RoomShow, ShowSettings
from arvex.skills._show_screens import SandScreens
from arvex.skills._show_wire import stamp

from .show_link_helpers import follower_idle, follower_tasks, wait_for
from .test_room_show import FakeDesk, FakeLights
from .test_sand_route import DILSHAN
from .test_show_screens import Spawner

NOW = 1_700_000_000_000


@pytest.fixture(autouse=True)
def _tkinter_found(monkeypatch):
    monkeypatch.setattr(_show_screens, "_has_tkinter", lambda: True)
    for key in [k for k in os.environ if k.startswith("ARVEX_")]:
        monkeypatch.delenv(key)  # this PC's own show settings never reach these tests (#1956)


class Cues:
    def __init__(self):
        self.seconds = []

    async def __call__(self, seconds):
        self.seconds.append(seconds)


def make(on=True, monitors=lambda: DILSHAN, spawn=None):
    spawn = spawn or Spawner()
    sand = SandScreens(spawn=spawn, monitors=monitors, windows=True, clock=lambda: 1000.0, host="dilshan")
    cues = Cues()
    return ShowFollower(sand, route_sha256(sand.cfg), lambda: on, cues), spawn, cues


def hello(f, now=NOW, sha=None, runner=RUNNER):
    msg = stamp({"type": "show_hello", "sha256": sha or f.sha, "runner": runner}, now)
    return msg, f.on_packet(msg, now)


def play(f, hello_msg, now=NOW, play_id="p1", show="wake", start=500):
    f.on_packet(stamp({"type": "show_play", "re": hello_msg["nonce"], "id": play_id, "show": show,
                       "start_in_ms": start}, now), now)


async def test_a_matching_hello_then_play_plays_the_joined_show_and_times_the_face():
    f, spawn, cues = make()
    msg, reply = hello(f)
    assert reply["type"] == "show_hello_ok" and reply["re"] == msg["nonce"]
    assert (reply["sha256"], reply["runner"]) == (f.sha, RUNNER) and reply["nonce"] != msg["nonce"]
    play(f, msg)
    play(f, msg)  # the second copy of the same play
    await wait_for(lambda: cues.seconds)
    await follower_idle()
    assert len(spawn.argvs) == 1 and spawn.argvs[0][-1] == "--joined" and "dilshan" in spawn.argvs[0]
    assert cues.seconds == [pytest.approx(0.5 + 9.8)]  # the sand reaches TOP after the whole route
    await f.close()
    assert spawn.procs[0].returncode is not None


async def test_a_slow_monitor_read_still_times_the_face_once():
    gate = threading.Event()  # the monitor read hangs in its thread until the test opens the gate (#1956)

    def slow_monitors():
        gate.wait(2.0)
        return DILSHAN

    f, spawn, cues = make(monitors=slow_monitors)
    msg, _ = hello(f)
    try:
        play(f, msg)
        play(f, msg)
        for _ in range(5):  # some loop turns, as the old fixed wait: the play is still in the monitor read
            await asyncio.sleep(0)
        assert cues.seconds == [] and spawn.argvs == [] and follower_tasks()
    finally:
        gate.set()
    await wait_for(lambda: cues.seconds)
    await follower_idle()
    assert len(spawn.argvs) == 1 and cues.seconds == [pytest.approx(0.5 + 9.8)]
    await f.close()


async def test_the_face_is_timed_when_the_child_starts_slowly():
    """#1956: red on DILSHAN only, `[] == [10.3]`. The sand child starts slower than the old fixed wait, so the face
    cue that follows it must be waited for, not timed out."""
    f, spawn, cues = make(spawn=Spawner(delay=0.1))
    msg, _ = hello(f)
    play(f, msg)
    await wait_for(lambda: cues.seconds)
    await follower_idle()
    assert len(spawn.argvs) == 1
    assert cues.seconds == [pytest.approx(0.5 + 9.8)]
    await f.close()


@pytest.mark.parametrize("case", ["no hello", "other hello", "stale hello", "route", "runner", "used hello"])
async def test_a_play_without_a_fresh_matching_hello_is_refused(case):
    f, spawn, _ = make()
    msg, _ = hello(f, sha="b" * 64 if case == "route" else None, runner="c1" if case == "runner" else RUNNER)
    if case == "no hello":
        f = make()[0]
        spawn = f.screens._spawn
    elif case == "other hello":
        msg = {**msg, "nonce": "someone-else"}
    elif case == "used hello":
        play(f, msg, play_id="first")
        await follower_idle()
        spawn.argvs.clear()
    play(f, msg, now=NOW + 5001 if case == "stale hello" else NOW)
    assert not follower_tasks()  # refused on the spot: no play started that could still spawn the sand
    await follower_idle()
    assert spawn.argvs == []
    await f.close()


async def test_a_mismatched_hello_still_gets_this_pcs_hash_back():
    f, _, _ = make()
    _, reply = hello(f, sha="b" * 64)
    assert reply["sha256"] == f.sha  # so the leader can say "route mismatch on DILSHAN"


@pytest.mark.parametrize("show, start", [("party", 500), ("wake", 9999), ("wake", -1), ("wake", "500"),
                                         ("wake", True)])
async def test_an_odd_show_or_start_is_refused(show, start):
    f, spawn, _ = make()
    msg, _ = hello(f)
    play(f, msg, show=show, start=start)
    assert not follower_tasks()
    await follower_idle()
    assert spawn.argvs == []


async def test_nothing_plays_while_the_wake_show_is_off():
    f, spawn, _ = make(on=False)
    msg, _ = hello(f)
    play(f, msg)
    assert not follower_tasks()
    await follower_idle()
    assert spawn.argvs == []


async def test_stop_with_the_play_id_ends_the_sand_and_another_id_does_not():
    f, spawn, cues = make()
    msg, _ = hello(f)
    play(f, msg, show="sleep")
    await follower_idle()
    assert f.screens.busy()
    f.on_packet(stamp({"type": "show_stop", "id": "other"}, NOW), NOW)
    assert not follower_tasks()  # no stop started
    await follower_idle()
    assert f.screens.busy()
    f.on_packet(stamp({"type": "show_stop", "id": "p1"}, NOW), NOW)
    await follower_idle()
    assert not f.screens.busy() and spawn.procs[0].terminated == 1
    assert cues.seconds == []  # no face cue on sleep


@pytest.mark.parametrize("error", [asyncio.TimeoutError, RuntimeError])
async def test_close_goes_on_when_the_screens_wont_stop(error, caplog):
    f, _, _ = make()

    async def stuck():
        raise error()

    f.screens.stop = stuck
    await f.close()  # "wake show off" and ARVEX closing must not fail here
    assert "would not stop" in caplog.text


async def test_the_follower_never_plays_lights_or_moves_the_desk():
    f, spawn, _ = make()
    lights, desk, cues = FakeLights(), FakeDesk(), Cues()
    show = RoomShow(f.screens, lights, desk, ShowSettings(scenes=True, desk=True), lambda t: asyncio.sleep(0), cues)
    show.follows = True
    msg, _ = hello(f)
    play(f, msg)  # a leader show
    assert show.sleep() is None  # its own sleep starts nothing
    await follower_idle()
    assert show.wake("wake") is None  # its own wake while the leader's sand plays: the sand forms the face
    assert show.wake("start") is None
    assert lights.scenes == [] and desk.moves == [] and len(spawn.argvs) == 1 and cues.seconds == []
    await f.close()
    await show.wake("wake")  # no leader show: the waking face forms at once
    assert cues.seconds == [0.0] and lights.scenes == [] and desk.moves == []
