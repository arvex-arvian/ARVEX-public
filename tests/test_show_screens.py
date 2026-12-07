"""`SandScreens`, the room show's real screens (#1719 part C1): starting, replacing and stopping the overlay child,
and the solo route check. A fake process and fake monitors: no real child, window or socket."""

import asyncio
import socket
import time

import pytest

from arvex.skills import _show_screens
from arvex.skills._show_room import RoomShow, ShowSettings
from arvex.skills._show_screens import CHILD, SandScreens, _spawn_child

from .test_room_show import FakeDesk, FakeLights
from .test_sand_route import DILSHAN, PRIVATE


class FakeProc:
    def __init__(self, stubborn=False):
        self.returncode, self.stubborn, self.terminated, self.killed = None, stubborn, 0, 0
        self.stdin = self
        self.stdout = self._lines()
        self._gone = asyncio.Event()

    async def _lines(self):
        yield b"ready\n"
        await self._gone.wait()

    def close(self):
        pass

    def terminate(self):
        self.terminated += 1
        if not self.stubborn:
            self._end(1)

    def kill(self):
        self.killed += 1
        self._end(-9)

    def _end(self, code):
        self.returncode = code
        self._gone.set()

    async def wait(self):
        await self._gone.wait()
        return self.returncode


class Spawner:
    def __init__(self, stubborn=False, delay=0.0):
        self.argvs, self.procs, self.stubborn, self.delay = [], [], stubborn, delay

    async def __call__(self, argv):
        self.argvs.append(argv)
        self.procs.append(FakeProc(self.stubborn))  # as a real start: the process exists before the call returns
        await asyncio.sleep(self.delay)
        return self.procs[-1]


@pytest.fixture(autouse=True)
def _tkinter_found(monkeypatch):
    monkeypatch.setattr(_show_screens, "_has_tkinter", lambda: True)  # CI may have no tkinter; never imported here


def screens(monitors=DILSHAN, **kw):
    spawn = kw.pop("spawn", None) or Spawner()
    return SandScreens(spawn=spawn, monitors=lambda: monitors, windows=True, clock=lambda: 1000.0, **kw), spawn


async def test_play_starts_one_child_with_fixed_arguments_and_returns_at_once():
    sand, spawn = screens()
    started = time.perf_counter()
    face_in = await sand.play("wake", 500, True)
    assert time.perf_counter() - started < 0.1
    assert face_in == pytest.approx(0.5 + 6.7)  # BOT, DLAP, ACER, then the face on TOP
    argv = spawn.argvs[0]
    assert argv[1:] == ["-m", CHILD, "--show", "wake", "--start-at", "1000500", "--host", "dilshan",
                        "--config", str(sand.route_file)]
    assert sand.busy()
    await sand.stop()


async def test_sleep_has_no_face_to_time_and_a_pc_without_top_plays_without_one():
    sand, _ = screens()
    assert await sand.play("sleep", 500, True) == 0.0
    sand, _ = screens(PRIVATE, host="private")
    assert await sand.play("wake", 500, True) == pytest.approx(0.5 + 1.7 + 1.4 + 2.2)  # the face on LAP


async def test_a_second_play_ends_the_first_child():
    sand, spawn = screens()
    await sand.play("wake", 500, True)
    await sand.play("sleep", 500, True)
    assert spawn.procs[0].terminated == 1 and spawn.procs[0].returncode is not None
    assert sand.busy() and spawn.procs[1].returncode is None
    await sand.stop()


async def test_stop_kills_a_child_that_ignores_terminate_after_300_ms():
    sand, spawn = screens(spawn=Spawner(stubborn=True))
    await sand.play("wake", 500, True)
    started = time.perf_counter()
    await sand.stop()
    assert spawn.procs[0].killed == 1 and 0.25 < time.perf_counter() - started < 0.5  # within 500 ms
    assert not sand.busy()


async def test_a_show_stopped_while_its_child_starts_leaves_no_child():
    spawn = Spawner(delay=0.05)
    sand, _ = screens(spawn=spawn)
    show = RoomShow(sand, FakeLights(), FakeDesk(), ShowSettings(scenes=True), lambda text: asyncio.sleep(0))
    task = show.wake("wake")
    await asyncio.sleep(0.02)  # the child is being started
    await show.stop()
    await asyncio.sleep(0.1)
    assert task.done() and spawn.procs and all(p.returncode is not None for p in spawn.procs)
    assert not sand.busy()


async def test_no_route_screen_on_this_pc_starts_nothing():
    sand, spawn = screens([])
    assert await sand.play("wake", 500, True) == 0.0 and spawn.argvs == []
    sand, spawn = screens(PRIVATE, host="dilshan")  # the wrong ARVEX_SHOW_HOST: no DILSHAN screens here
    assert await sand.play("wake", 500, True) == 0.0 and spawn.argvs == []


async def test_the_route_check_is_solo_without_opening_a_socket(monkeypatch):
    monkeypatch.setattr(socket, "socket", lambda *a, **kw: pytest.fail("no socket in part C1"))
    check = await screens()[0].peer_check()
    assert check.ok is False and check.reason == "follower link not built yet" and check.push is False


def test_not_available_without_the_route_file_windows_or_tkinter(tmp_path, monkeypatch):
    assert screens()[0].available is True
    assert SandScreens(route_file=tmp_path / "none.json", windows=True).available is False
    assert SandScreens(windows=False).available is False
    monkeypatch.setattr(_show_screens, "_has_tkinter", lambda: False)
    assert SandScreens(windows=True).available is False


async def test_an_unavailable_runner_starts_nothing():
    spawn = Spawner()
    sand = SandScreens(spawn=spawn, windows=False)
    assert await sand.play("wake", 500, True) == 0.0 and spawn.argvs == []


async def test_tests_can_never_start_the_real_overlay():
    sand = SandScreens(monitors=lambda: DILSHAN, windows=True)  # the default spawn, refused by conftest
    with pytest.raises(RuntimeError):
        await sand.play("wake", 500, True)
    assert not sand.busy()


async def test_the_sand_child_never_gets_the_show_key(monkeypatch):
    """The child only draws; the link's key stays in ARVEX (security review, #1937). A fake exec, no real child."""
    seen = {}

    async def fake_exec(*argv, **kwargs):
        seen.update(kwargs)
        return FakeProc()

    monkeypatch.setenv("ARVEX_SHOW_KEY", "k" * 40)
    monkeypatch.setenv("ARVEX_SHOW_PORT", "21401")
    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    await _spawn_child(["python", "-m", CHILD])  # imported before conftest swaps the module's copy for a refusal
    assert "ARVEX_SHOW_KEY" not in seen["env"] and seen["env"]["ARVEX_SHOW_PORT"] == "21401"
