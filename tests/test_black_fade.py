"""The slow fade to black of a sleep: a fake tkinter and clock, no real window."""

from arvex.skills._black_windows import Blackout

A, B = (0, 0, 10, 10), (10, 0, 10, 10)


class FakeWin:
    def __init__(self):
        self.alphas = []

    def attributes(self, name, value):
        if name == "-alpha":
            self.alphas.append(value)

    def __getattr__(self, _name):
        return lambda *a, **k: None


class FakeTk:
    def __init__(self):
        self.later = []
        self.root = FakeWin()
        self.root.after = lambda ms, fn: self.later.append(fn)

    def Tk(self):  # noqa: N802 - tkinter's name
        return self.root

    def Toplevel(self, _root):  # noqa: N802
        return FakeWin()


def make():
    tk, now = FakeTk(), [0.0]
    return Blackout(tk, lambda w: None, lambda w, on: None, lambda: now[0]), tk, now


def test_the_windows_go_from_clear_to_black_and_then_stop_stepping():
    black, tk, now = make()
    assert black.show([A, B], 1000) == 2
    assert black.windows[A].alphas == [0.0]
    now[0] = 0.5
    tk.later.pop()()
    assert black.windows[B].alphas[-1] == 0.5
    now[0] = 1.2
    tk.later.pop()()
    assert black.windows[A].alphas[-1] == 1.0 and tk.later == []


def test_one_already_black_stays_black_and_a_plain_show_ends_the_fade():
    black, tk, now = make()
    black.show([A])
    black.show([A, B], 1000)
    assert black.windows[A].alphas == [1.0] and black.windows[B].alphas == [0.0]
    black.show([A, B])  # the dark wake takes over mid-fade
    assert black.windows[B].alphas[-1] == 1.0
    tk.later.pop()()
    assert black.windows[B].alphas[-1] == 1.0 and tk.later == []


def test_hiding_ends_the_fade():
    black, tk, _ = make()
    black.show([A], 1000)
    black.hide()
    tk.later.pop()()
    assert black.windows[A].alphas == [0.0] and not black.up and tk.later == []
