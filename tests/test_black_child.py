"""The warm black-screen helper of game mode (#1944): its commands, its windows (a fake tkinter), Esc twice and the
end of stdin. No real window and no real process."""

import json
import queue

import pytest

from arvex.skills import _black_main
from arvex.skills._black_main import Helper, parse_command, read_stdin
from arvex.skills._black_windows import Blackout

from .sand_child_fakes import FakeTk

A, B, C = (0, 0, 1920, 1200), (-13, -1080, 1920, 1080), (1907, -1707, 3440, 1440)


def black(tk=None):
    shown = []
    out = Blackout(tk or FakeTk(), no_focus=lambda w: None, set_shown=lambda w, on: shown.append((w, on)))
    return out, shown


def helper(esc=lambda: False, clock=lambda: 0.0):
    b, _ = black()
    inbox, said = queue.Queue(), []
    return Helper(b, inbox, said.append, esc, clock), inbox, said


def line(**cmd):
    return json.dumps(cmd) + "\n"


def test_parse_command_takes_only_show_hide_and_quit_with_int_rects():
    assert parse_command(line(op="show", id=1, rects=[list(A)]))["rects"] == [A]
    assert parse_command(line(op="hide", id=2)) == {"op": "hide", "id": 2}
    for bad in ("not json", line(op="run", id=1), line(op="show", rects=[[0, 0, 0, 10]]),
                line(op="show", rects=[[0, 0, "1920", 10]]), line(op="show", rects=[[0, 0, 1.5, 10]]),
                line(op="show", rects=[[0, 0, 10]]), line(op="show", rects=[list(A)] * 9), json.dumps([1])):
        assert parse_command(bad) is None, bad


def test_show_makes_each_window_once_and_keeps_it_for_the_next_show():
    b, shown = black()
    assert b.show([A, B]) == 2
    windows = dict(b.windows)
    b.hide()
    assert b.up == set()
    assert b.show([A, B]) == 2 and b.windows == windows  # warm: no new windows the second time
    assert b.show([A]) == 1 and b.up == {A}  # B went down
    assert (windows[B], False) == shown[-2]


def test_a_half_made_window_is_destroyed_and_close_never_raises():
    tk = FakeTk(destroy_fails=True)
    b, _ = black(tk)
    b._no_focus = lambda w: (_ for _ in ()).throw(OSError("no handle"))
    with pytest.raises(OSError):
        b.show([A])
    assert b.up == set() and b.windows == {} and tk.opened[-1].destroyed
    b.close()  # the root's destroy raises too: still no error


def test_the_helper_answers_each_command_with_its_id():
    h, inbox, said = helper()
    for msg in (line(op="show", id=1, rects=[list(A), list(B)]), line(op="hide", id=2), "junk\n",
                line(op="show", id=3, rects="x")):
        inbox.put(msg)
    assert h.pump() is True
    assert said == [{"id": 1, "ok": "shown", "n": 2}, {"id": 2, "ok": "hidden"},
                    {"id": None, "error": "bad command"}, {"id": 3, "error": "bad command"}]


def test_a_window_error_is_answered_and_the_helper_keeps_going():
    h, inbox, said = helper()
    h.black.show = lambda rects: (_ for _ in ()).throw(RuntimeError("no window"))
    inbox.put(line(op="show", id=1, rects=[list(A)]))
    inbox.put(line(op="hide", id=2))
    assert h.pump() is True
    assert said == [{"id": 1, "error": "RuntimeError"}, {"id": 2, "ok": "hidden"}]


def test_quit_or_the_end_of_stdin_ends_the_helper():
    h, inbox, _ = helper()
    inbox.put(line(op="quit"))
    assert h.pump() is False
    h, inbox, _ = helper()
    inbox.put(None)
    assert h.pump() is False


def test_esc_twice_hides_the_windows_but_once_or_slowly_does_not():
    keys, now = [False], [0.0]
    h, inbox, said = helper(esc=lambda: keys[0], clock=lambda: now[0])
    inbox.put(line(op="show", id=1, rects=[list(A)]))
    h.pump()

    def tap(at):
        now[0] = at
        keys[0] = True
        h.pump()
        h.pump()  # held down: one press, not many
        keys[0] = False
        h.pump()

    tap(1.0)
    tap(2.0)  # 1 s later: too slow
    assert h.black.up == {A}
    tap(2.5)
    assert h.black.up == set() and said[-1] == {"ok": "esc"}


def test_read_stdin_queues_lines_then_none_and_ends(monkeypatch):
    class Stdin:
        buffer = __import__("io").BytesIO(b'{"op": "hide", "id": 1}\n')

    monkeypatch.setattr(_black_main.sys, "stdin", Stdin)
    inbox, ended = queue.Queue(), []
    read_stdin(inbox, lambda: ended.append(True))
    assert inbox.get_nowait().startswith('{"op": "hide"') and inbox.get_nowait() is None and ended == [True]
