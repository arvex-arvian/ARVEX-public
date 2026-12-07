"""Shared fakes for the sand overlay child's tests (#1719 parts C1 and C2): a fake tkinter, canvases and stage, so
no test opens a real window."""

from arvex.skills._sand_model import SandModel
from arvex.skills._sand_route import load_route

SIZES = {"BOT": (3440, 1440), "TOP": (3440, 1440)}


class FakeCanvas:
    def __init__(self):
        self.ops = []

    def delete(self, *tags):
        self.ops.clear()

    def create_oval(self, *xy, **kw):
        self.ops.append(("oval", xy, kw))

    def create_text(self, *xy, **kw):
        self.ops.append(("text", xy, kw))

    def pack(self, **kw):
        pass


class FakeWindow:
    def __init__(self, tk, *args):
        self.tk, self.destroyed, self.calls = tk, False, []
        tk.opened.append(self)
        if len(tk.opened) == tk.fail_on:
            raise RuntimeError("no more windows")

    def __getattr__(self, name):
        return lambda *a, **kw: self.calls.append((name, a))

    def destroy(self):
        self.destroyed = True
        if self.tk.destroy_fails:
            raise RuntimeError("already gone")


class FakeTk:
    def __init__(self, fail_on=0, destroy_fails=False):
        self.opened, self.fail_on, self.destroy_fails = [], fail_on, destroy_fails
        self.Tk = lambda: FakeWindow(self)
        self.Toplevel = lambda root: FakeWindow(self)
        self.Canvas = lambda *a, **kw: FakeCanvas()


class FakeStage:
    """Runs `after` callbacks one by one, as tkinter's main loop would, until `quit`."""

    def __init__(self, fail=False):
        self.canvases, self.queue, self.fail = {"TOP": FakeCanvas()}, [], fail
        self.quit_called = self.closed = False

    def after(self, ms, fn):
        self.queue.append(fn)

    def paint(self):
        if self.fail:
            raise RuntimeError("paint failed")

    def mainloop(self):
        while self.queue and not self.quit_called:
            self.queue.pop(0)()

    def quit(self):
        self.quit_called = True

    def close(self):
        self.closed = True


def model(kind="wake"):
    return SandModel(load_route(), kind, "TOP", set(SIZES))
