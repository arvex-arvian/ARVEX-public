"""Closing ARVEX's windows in-process and waiting for them (#1964): only real ARVEX windows, their WebView2 too,
and the PowerShell way when anything goes wrong. Uses fake processes only: no real process is ever touched."""
from types import SimpleNamespace

import pytest

from arvex import launcher, window_close
from arvex.skills import SkillContext, _face_reopen
from arvex.skills.face_screen import FaceScreenSkill


class Proc:
    def __init__(self, name, cmd, children=(), exits=True):
        self._name, self._cmd, self._children, self.exits = name, cmd, list(children), exits
        self.killed = False

    def name(self):
        return self._name

    def cmdline(self):
        if self._cmd is None:
            raise PermissionError("access denied")
        return self._cmd

    def children(self, recursive=False):
        return self._children

    def kill(self):
        self.killed = True


class FakePsutil:
    def __init__(self, procs):
        self.procs = procs
        self.waited = None

    def process_iter(self):
        return iter(self.procs)

    def wait_procs(self, procs, timeout):
        self.waited = (list(procs), timeout)
        alive = [p for p in procs if not (p.killed and p.exits)]
        return [p for p in procs if p not in alive], alive


def py(*args, name="pythonw.exe"):
    return Proc(name, ["pythonw.exe", "-m", "arvex.appwindow", *args])


def test_finds_the_same_windows_as_the_powershell_filter():
    face, side1, side10 = py("--url", "x"), py("--side", "--screen", "1"), py("--side", "--screen", "10")
    other = Proc("python.exe", ["python", "-c", "print('-m arvex.appwindow')"])  # only mentions it
    notepad = Proc("notepad.exe", ["notepad", "-m", "arvex.appwindow", "x"])
    hidden = Proc("python.exe", None)
    procs = [face, side1, side10, other, notepad, hidden]
    assert window_close.own_windows(procs, face_too=True) == [face, side1, side10]
    assert window_close.own_windows(procs, face_too=False) == [side1, side10]
    assert window_close.own_windows(procs, screen=1) == [side1]  # never screen 10


def test_stops_windows_with_their_webview_and_waits():
    webview = Proc("msedgewebview2.exe", ["msedgewebview2.exe"])
    face = py("--url", "x")
    face._children = [webview]
    fake = FakePsutil([face])
    assert window_close.close_windows_and_wait(psutil_mod=fake) is True
    assert face.killed and webview.killed
    assert fake.waited == ([webview, face], window_close.EXIT_WAIT)


def test_a_window_still_exiting_returns_false():
    face = py("--url", "x")
    face.exits = False
    assert window_close.close_windows_and_wait(psutil_mod=FakePsutil([face])) is False


def test_nothing_open_is_already_gone():
    assert window_close.close_windows_and_wait(psutil_mod=FakePsutil([])) is True


def test_falls_back_to_powershell_on_trouble(monkeypatch):
    used = []
    monkeypatch.setattr(launcher, "close_screen_windows", lambda face_too, screen: used.append((face_too, screen)))

    class Broken(FakePsutil):
        def process_iter(self):
            raise OSError("no")

    assert window_close.close_windows_and_wait(True, psutil_mod=Broken([])) is False
    assert used == [(True, None)]


def test_off_windows_it_does_nothing(monkeypatch):
    monkeypatch.setattr(window_close.sys, "platform", "linux")
    assert window_close.close_windows_and_wait() is False


@pytest.mark.parametrize("exited, pause", [(True, _face_reopen.EXITED_PAUSE), (None, 1.0), (False, 1.0)])
async def test_the_face_move_skips_the_pause_only_when_the_windows_exited(tmp_path, monkeypatch, exited, pause):
    from arvex.monitors import Monitor
    from arvex.screens import Screens, plan_screens

    monkeypatch.setattr("arvex.skills.face_screen.REOPEN_PAUSE", 1.0)
    mons = [Monitor(1, -1920, 0, 1920, 1080), Monitor(2, 0, 0, 1920, 1080, primary=True)]
    screens = Screens("http://127.0.0.1:8765", plan_screens(mons, "2"), lambda *a: None,
                      saved_path=tmp_path / "screens.json")
    assistant = SimpleNamespace(screens=screens, close_windows=lambda: exited, open_windows=lambda: None)
    skill = FaceScreenSkill()
    pauses = []
    monkeypatch.setattr(skill._reopen, "start", lambda reopen, close, p, number, started: pauses.append(p))
    monkeypatch.setattr(skill, "_monitors", lambda _screens: _async(mons))
    assert await skill.run(SkillContext(assistant=assistant), ("move", 1)) == "Moving to screen 1."
    assert pauses == [pause]


async def _async(value):
    return value
