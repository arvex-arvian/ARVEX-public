"""The sand child's per-window spans (#1719 part C2): windows start hidden, each is up only while the sand is on
its screen, and showing one never takes focus. Fake tkinter and a fake user32 only: no real window or display."""

import sys
import types

import pytest

from arvex.skills import _sand_main
from arvex.skills._sand_draw import SandArt
from arvex.skills._sand_main import Player
from arvex.skills._sand_stage import SW_HIDE, SW_SHOWNOACTIVATE, Stage, show_no_activate

from .sand_child_fakes import FakeCanvas, FakeStage, FakeTk, FakeWindow, model


def test_the_windows_start_hidden_and_show_only_when_asked():
    tk, shown = FakeTk(), []
    stage = Stage({"BOT": (0, 0, 10, 10), "TOP": (0, 20, 10, 10)}, tk, lambda w: None,
                  lambda w, on: shown.append((tk.opened.index(w), on)))
    assert shown == [(1, False), (2, False)] and stage.shown == {"BOT": False, "TOP": False}
    stage.show("TOP", True)
    stage.show("TOP", True)  # already up: no second call
    stage.show("BOT", False)  # already down
    stage.show("NOPE", True)  # not this PC's
    assert shown[2:] == [(2, True)]
    stage.close()
    stage.show("TOP", False)  # after close: nothing, no error
    assert shown[2:] == [(2, True)]


def test_hiding_off_windows_uses_tkinter_and_never_activates(monkeypatch):
    monkeypatch.setattr("sys.platform", "linux")
    win = FakeWindow(FakeTk())
    show_no_activate(win, True)
    show_no_activate(win, False)
    assert [c[0] for c in win.calls] == ["deiconify", "withdraw"]


@pytest.mark.parametrize("parent, want_hwnd", [(77, 77), (0, 42)])
def test_on_windows_the_wrapper_is_shown_without_activating(monkeypatch, parent, want_hwnd):
    calls = []
    user32 = types.SimpleNamespace(GetParent=lambda hwnd: parent, ShowWindow=lambda *a: calls.append(a))
    monkeypatch.setattr("sys.platform", "win32")
    monkeypatch.setattr("ctypes.windll", types.SimpleNamespace(user32=user32), raising=False)
    win = types.SimpleNamespace(winfo_id=lambda: 42, deiconify=lambda: pytest.fail("deiconify activates"),
                                withdraw=lambda: pytest.fail("not on Windows"))
    show_no_activate(win, True)
    show_no_activate(win, False)
    assert calls == [(want_hwnd, SW_SHOWNOACTIVATE), (want_hwnd, SW_HIDE)]  # the frame tkinter wraps, if any


class SpanStage(FakeStage):
    """Two screens; records which windows are up at each frame and which canvases were drawn."""

    def __init__(self):
        super().__init__()
        self.canvases = {"LEN": FakeCanvas(), "TOP": FakeCanvas()}
        self.up = {"LEN": False, "TOP": False}
        self.log = []

    def show(self, sid, on):
        self.up[sid] = on

    def paint(self):
        self.log.append(dict(self.up))


def test_each_window_is_up_only_in_its_span_and_hidden_ones_are_not_drawn():
    times = iter([-1.0, 0.5, 2.0, 4.5, 9.0, 99.0])
    stage = SpanStage()
    drawn = []
    art = SandArt(model(), {"LEN": (3440, 1440), "TOP": (3440, 1440)})
    art.frame = lambda t, canvases: drawn.append(sorted(canvases))
    player = Player(stage, art, lambda: next(times), 10.0, spans={"LEN": (-0.3, 4.1), "TOP": (8.5, 10.0)})
    assert player.play() == "finished" and stage.closed
    assert drawn == [["LEN"], ["LEN"], [], ["TOP"]]  # nothing before -0.5 s
    assert stage.log == [{"LEN": True, "TOP": False}, {"LEN": True, "TOP": False},
                         {"LEN": False, "TOP": False}, {"LEN": False, "TOP": True}]


def test_the_child_gives_every_window_its_span_from_the_joined_timeline(monkeypatch, capsys):
    from .test_sand_route import DILSHAN

    seen = {}

    class Done:
        reason, clock, total = "finished", staticmethod(lambda: 0.0), 1.0

        def __init__(self, stage, art, clock, total, **kw):
            seen.update(kw, total=total)

        def play(self):
            return "finished"

        def summary(self):
            return ""

    monkeypatch.setattr("arvex.monitors.list_monitors", lambda: DILSHAN)
    monkeypatch.setitem(sys.modules, "tkinter", types.ModuleType("tkinter"))
    monkeypatch.setattr(_sand_main, "Stage", lambda *a: None)
    monkeypatch.setattr(_sand_main, "Player", Done)
    assert _sand_main.main(["--show", "wake", "--start-at", "1", "--host", "dilshan", "--joined"]) == 0
    spans = seen["spans"]
    assert set(spans) == {"BOT", "DLAP", "ACER", "TOP"}
    assert spans["BOT"][0] == pytest.approx(3.1 - 0.3) and spans["TOP"][1] == seen["total"]
