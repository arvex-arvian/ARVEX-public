"""Game mode's screens (#1944): which screens go black on DILSHAN, PRIVATE and an unknown layout, and
`BlackScreens` talking to the warm helper: show, hide, a dead helper started again once, a silent one ended, and
no keys in its environment. A fake process: no real child or window."""

import asyncio
import json

from arvex.monitors import Monitor
from arvex.skills import _mode_screens
from arvex.skills._mode_screens import CHILD, BlackScreens, black_rects
from arvex.skills._sand_route import load_route

from .test_sand_route import DILSHAN, PRIVATE

UNKNOWN = [Monitor(1, 0, 0, 2560, 1440), Monitor(2, 2560, 0, 1280, 1024)]


def test_dilshan_leaves_exactly_bot_and_private_blacks_out_lap_and_len():
    cfg = load_route()
    assert set(black_rects(cfg, "", DILSHAN, {"BOT"})) == {"TOP", "ACER", "DLAP"}
    assert black_rects(cfg, "", PRIVATE, {"BOT"}) == {"LAP": (0, 0, 1920, 1080), "LEN": (-1080, -1480, 1080, 2560)}
    assert black_rects(cfg, "dilshan", DILSHAN, {"BOT"})["TOP"] == (1907, -1707, 3440, 1440)


def test_an_unknown_layout_or_no_route_blacks_out_nothing():
    cfg = load_route()
    assert black_rects(cfg, "", UNKNOWN, {"BOT"}) == {}
    assert black_rects(cfg, "private", DILSHAN, {"BOT"}) == {}  # never the other PC's screens
    assert black_rects(None, "dilshan", DILSHAN, {"BOT"}) == {}


def test_bot_unplugged_by_the_ps5_input_still_finds_dilshan_and_keeps_bot_alone():
    assert set(black_rects(load_route(), "", DILSHAN[1:], {"BOT"})) == {"TOP", "ACER", "DLAP"}


class FakeChild:
    """Answers like the helper: `mode` "ok", "silent" (never answers), "dead" (the pipe is broken) or "cold" (never
    gets ready)."""

    def __init__(self, mode="ok"):
        self.mode, self.got, self.returncode, self.killed, self.closed = mode, [], None, False, False
        self.stdin, self.stdout = self, self
        self._lines: asyncio.Queue = asyncio.Queue()
        if mode != "cold":
            self.ready()

    def ready(self):
        self._lines.put_nowait(b'{"ok": "ready"}\n')

    def write(self, data):
        self.got.append(json.loads(data))

    async def drain(self):
        if self.mode == "dead":
            raise BrokenPipeError
        cmd = self.got[-1]
        if self.mode == "ok":
            self._lines.put_nowait(b"Traceback noise\n")
            self._lines.put_nowait(b'{"ok": "esc"}\n')
            reply = {"id": cmd["id"], "ok": "shown", "n": len(cmd["rects"])} if cmd["op"] == "show" else \
                {"id": cmd["id"], "ok": "hidden"}
            self._lines.put_nowait(json.dumps(reply).encode() + b"\n")

    async def readline(self):
        return await self._lines.get()

    def close(self):
        self.closed = True
        if self.mode not in ("silent", "cold"):
            self.returncode = 0

    def kill(self):
        self.killed, self.returncode = True, -9

    async def wait(self):
        while self.returncode is None:
            await asyncio.sleep(0.01)
        return self.returncode


class Spawn:
    def __init__(self, *modes):
        self.modes, self.children, self.argvs = list(modes), [], []

    async def __call__(self, argv):
        self.argvs.append(argv)
        self.children.append(FakeChild(self.modes.pop(0) if self.modes else "ok"))
        return self.children[-1]


async def test_warm_starts_one_child_and_show_and_hide_reuse_it():
    spawn = Spawn()
    screens = BlackScreens(spawn, windows=True)
    await screens.warm()
    assert await screens.show([(0, 0, 10, 10), (10, 0, 10, 10)]) == 2
    assert await screens.hide() is True
    assert len(spawn.children) == 1 and spawn.argvs[0][1:] == ["-m", CHILD]
    assert [c["op"] for c in spawn.children[0].got] == ["show", "hide"]


async def test_a_dead_helper_is_started_again_once():
    spawn = Spawn("dead", "ok")
    screens = BlackScreens(spawn, windows=True)
    assert await screens.show([(0, 0, 10, 10)]) == 1
    assert len(spawn.children) == 2 and spawn.children[0].closed


async def test_two_dead_helpers_give_up_with_nothing_shown():
    screens = BlackScreens(Spawn("dead", "dead", "dead"), windows=True)
    assert await screens.show([(0, 0, 10, 10)]) == 0


async def test_a_slow_cold_start_gets_its_own_time_and_does_not_eat_the_reply_limit(monkeypatch):
    monkeypatch.setattr(_mode_screens, "REPLY_TIMEOUT", 0.05)
    spawn = Spawn("cold")
    screens = BlackScreens(spawn, windows=True)
    show = asyncio.create_task(screens.show([(0, 0, 10, 10)]))
    await asyncio.sleep(0.15)  # three reply limits go by while the child starts
    spawn.children[0].mode = "ok"
    spawn.children[0].ready()
    assert await show == 1 and len(spawn.children) == 1


async def test_a_helper_that_never_gets_ready_is_ended(monkeypatch):
    monkeypatch.setattr(_mode_screens, "READY_TIMEOUT", 0.05)
    monkeypatch.setattr(_mode_screens, "KILL_AFTER", 0.05)
    spawn = Spawn("cold")
    screens = BlackScreens(spawn, windows=True)
    assert await screens.show([(0, 0, 10, 10)]) == 0
    assert len(spawn.children) == 1 and spawn.children[0].killed and spawn.children[0].got == []


async def test_a_silent_helper_is_killed_within_the_limit(monkeypatch):
    monkeypatch.setattr(_mode_screens, "REPLY_TIMEOUT", 0.05)
    monkeypatch.setattr(_mode_screens, "KILL_AFTER", 0.05)
    spawn = Spawn("silent")
    screens = BlackScreens(spawn, windows=True)
    assert await screens.show([(0, 0, 10, 10)]) == 0
    assert spawn.children[0].killed


async def test_hide_with_a_silent_helper_ends_it_so_its_windows_close(monkeypatch):
    monkeypatch.setattr(_mode_screens, "REPLY_TIMEOUT", 0.05)
    monkeypatch.setattr(_mode_screens, "KILL_AFTER", 0.05)
    spawn = Spawn()
    screens = BlackScreens(spawn, windows=True)
    await screens.show([(0, 0, 10, 10)])
    spawn.children[0].mode = "silent"
    assert await screens.hide() is False and spawn.children[0].killed
    assert await screens.hide() is True  # no helper left: nothing up


async def test_close_closes_the_helpers_stdin_and_off_windows_nothing_starts():
    spawn = Spawn()
    screens = BlackScreens(spawn, windows=True)
    await screens.warm()
    await screens.close()
    assert spawn.children[0].closed
    off = BlackScreens(Spawn(), windows=False)
    assert not off.available and await off.show([(0, 0, 10, 10)]) == 0


async def test_the_helper_never_gets_keys_or_tokens(monkeypatch):
    seen = {}

    async def fake_exec(*argv, **kw):
        seen.update(kw["env"])
        return FakeChild()

    monkeypatch.setattr(_mode_screens.asyncio, "create_subprocess_exec", fake_exec)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setenv("ARVEX_SHOW_KEY", "x")
    monkeypatch.setenv("GITHUB_TOKEN", "x")
    monkeypatch.setenv("ARVEX_SHOW_HOST", "dilshan")
    await _mode_screens._spawn_child(["python"])
    assert "ARVEX_SHOW_HOST" in seen
    assert not {"ANTHROPIC_API_KEY", "ARVEX_SHOW_KEY", "GITHUB_TOKEN"} & set(seen)
