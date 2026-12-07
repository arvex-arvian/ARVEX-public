"""The sand child after a show (#1961): a child that came up after the show was over says `late` (not `finished
frames=0`), its `ready` line says how late it was, it starts at normal priority and lowers itself only once its
windows are up, it ends with code 0 without Python's teardown, and ARVEX logs every exit code. Fakes only."""

import asyncio
import logging
import sys
import types

from arvex.skills import _sand_main, _show_screens
from arvex.skills._sand_draw import SandArt
from arvex.skills._sand_main import Player
from arvex.skills._sand_stage import below_normal
from arvex.skills._show_screens import CHILD, _spawn_child

from .sand_child_fakes import FakeStage, model
from .test_sand_route import DILSHAN
from .test_show_screens import FakeProc


def test_a_child_up_after_the_show_ended_says_late_not_finished():
    m = model()
    player = Player(FakeStage(), SandArt(m, {"TOP": (3440, 1440)}), lambda: m.total + 1.0, m.total)
    assert player.play() == "late" and player.frames == 0


def test_a_child_up_in_time_draws_and_finishes():
    t = iter(i / 60 for i in range(10_000))
    m = model()
    player = Player(FakeStage(), SandArt(m, {"TOP": (3440, 1440)}), lambda: next(t), m.total)
    assert player.play() == "finished" and player.frames > 0


def test_ready_says_how_late_and_the_priority_drops_only_after(monkeypatch, capsys):
    said = []

    class Late:
        def __init__(self, stage, art, clock, total, **kw):
            self.clock, self.total, self.reason = (lambda: 2.5), total, "finished"

        def play(self):
            return "finished"

        def summary(self):
            return "frames=0"

    monkeypatch.setattr("arvex.monitors.list_monitors", lambda: DILSHAN)
    monkeypatch.setitem(sys.modules, "tkinter", types.ModuleType("tkinter"))
    monkeypatch.setattr(_sand_main, "Stage", lambda *a: None)
    monkeypatch.setattr(_sand_main, "Player", Late)
    monkeypatch.setattr(_sand_main, "say", said.append)
    monkeypatch.setattr(_sand_main, "below_normal", lambda: said.append("lowered"))
    monkeypatch.setattr(_sand_main, "_watchdog", lambda player: None)
    assert _sand_main.main(["--show", "wake", "--start-at", "1", "--host", "dilshan", "--joined"]) == 0
    assert said == ["ready late_ms=2500", "lowered", "done finished frames=0"]


def test_the_child_ends_with_its_code_and_skips_pythons_teardown(monkeypatch):
    ended = []
    monkeypatch.setattr(_sand_main, "main", lambda argv=None: 0)
    monkeypatch.setattr(_sand_main.os, "_exit", ended.append)
    _sand_main.run([])
    assert ended == [0]


async def test_arvex_logs_a_clean_exit_code_too(caplog):
    caplog.set_level(logging.INFO, "arvex.room_show")
    proc = FakeProc()
    watch = asyncio.create_task(_show_screens._watch(proc))
    await asyncio.sleep(0)
    proc._end(0)
    await asyncio.wait_for(watch, 1.0)
    assert "Room show: sand ready" in caplog.text
    assert "Room show: the sand child ended with code 0" in caplog.text


async def test_the_child_starts_at_normal_priority_on_windows(monkeypatch):
    seen = {}

    async def fake_exec(*argv, **kwargs):
        seen.update(kwargs)
        return FakeProc()

    monkeypatch.setattr(_show_screens.sys, "platform", "win32")
    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    await _spawn_child(["python", "-m", CHILD])
    assert not seen["creationflags"] & 0x00004000  # BELOW_NORMAL_PRIORITY_CLASS comes from the child, once up


def test_lowering_the_priority_is_windows_only(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    below_normal()  # no ctypes.windll here: nothing to do, no error


def test_an_error_in_the_child_is_printed_before_it_ends_with_code_1(monkeypatch, capsys):
    """#2210: `os._exit` skips Python's own error report, so the child prints it first (lesson 15)."""
    ended = []

    def broken(argv=None):
        raise RuntimeError("Tk couldn't open the window")

    monkeypatch.setattr(_sand_main, "main", broken)
    monkeypatch.setattr(_sand_main.os, "_exit", ended.append)
    _sand_main.run([])
    assert ended == [1]
    said = capsys.readouterr()
    assert "Traceback" in said.err and "RuntimeError: Tk couldn't open the window" in said.err
    assert said.out.strip().endswith("done error RuntimeError")  # ARVEX logs "done" lines at info
