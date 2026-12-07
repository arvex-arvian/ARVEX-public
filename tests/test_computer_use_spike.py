"""Tests for prototypes/computer-use. No screen, key, mic or network."""
import pathlib
import sys
import threading
from types import SimpleNamespace as NS

import pytest

SPIKE = pathlib.Path(__file__).resolve().parent.parent / "prototypes" / "computer-use"


@pytest.fixture(scope="module", autouse=True)
def spike_path():
    sys.path.insert(0, str(SPIKE))
    yield
    sys.path.remove(str(SPIKE))
    for m in ("loop", "screen", "run"):
        sys.modules.pop(m, None)


def use(name, i=1, **inp):
    return NS(type="tool_use", id=f"t{i}", name=name, input=inp)


DONE = [NS(type="text", text="ok")]


class Client:
    """Scripted replies; once they run out it keeps asking for screenshots."""

    def __init__(self, replies, tokens=(10, 5)):
        self.replies, self.tokens, self.calls = list(replies), tokens, 0
        self.messages = self

    def create(self, **kw):
        self.calls += 1
        content = self.replies.pop(0) if self.replies else [use("screenshot")]
        return NS(content=content, usage=NS(input_tokens=self.tokens[0], output_tokens=self.tokens[1]))


def test_done_on_end_turn():
    from loop import run_task
    from screen import FakeScreen

    s = FakeScreen()
    r = run_task("t", Client([[use("left_click", coordinate=[784, 441])], DONE]), s)
    assert r.outcome == "done" and r.steps == 1
    assert ("click", 960, 540) in s.actions


def test_step_cap():
    from loop import Limits, run_task
    from screen import FakeScreen

    r = run_task("t", Client([]), FakeScreen(), Limits(max_steps=3))
    assert r.outcome == "max_steps" and r.steps == 3


def test_timeout_with_injected_clock():
    from loop import run_task
    from screen import FakeScreen

    ticks = iter(range(0, 1000, 60))
    r = run_task("t", Client([]), FakeScreen(), clock=lambda: next(ticks))
    assert r.outcome == "timeout"


def test_esc_event_stops_before_acting():
    from loop import run_task
    from screen import FakeScreen

    stop = threading.Event()
    stop.set()
    s = FakeScreen()
    c = Client([])
    r = run_task("t", c, s, stop=stop)
    assert r.outcome == "esc" and c.calls == 0 and s.actions == []


def test_cost_cap():
    from loop import Limits, run_task
    from screen import FakeScreen

    r = run_task("t", Client([], tokens=(100_000, 10_000)), FakeScreen(), Limits(max_usd=0.5))
    assert r.outcome == "cost_cap"


@pytest.mark.parametrize(
    "name,inp",
    [
        ("key", {"text": "Escape"}),
        ("key", {"text": "alt+F4"}),
        ("key", {"text": "ctrl+alt+Delete"}),
        ("key", {"text": "super+r"}),
        ("right_click", {"coordinate": [1, 1]}),
        ("double_click", {"coordinate": [1, 1]}),
        ("left_click_drag", {"coordinate": [1, 1], "start_coordinate": [2, 2]}),
        ("type", {"text": "x" * 201}),
        ("type", {"text": "cmd\n"}),
        ("type", {"text": "a\tb"}),
        ("type", {"text": "a\rb"}),
        ("type", {"text": "powershell -w hidden -c calc"}),
        ("left_click", {"coordinate": [1, 1], "text": "ctrl"}),
    ],
)
def test_rejected_actions_count_as_a_step_and_do_nothing(name, inp):
    from loop import run_task
    from screen import FakeScreen

    s = FakeScreen()
    r = run_task("t", Client([[use(name, **inp)], DONE]), s)
    assert r.steps == 1 and r.outcome == "done"
    assert s.actions == []


def test_allowed_key_and_type():
    from loop import _perform
    from screen import FakeScreen

    s = FakeScreen()
    _perform(s, "key", {"text": "Enter"})
    _perform(s, "type", {"text": "calc"})
    assert s.actions == [("key", "enter"), ("type", "calc")]


@pytest.mark.parametrize("text", ["powershell -c calc", "cmd", "free text"])
def test_free_text_is_rejected_whatever_came_before(text):
    from loop import _perform
    from screen import FakeScreen, Rejected

    s = FakeScreen()
    _perform(s, "key", {"text": "win"})
    _perform(s, "left_click", {"coordinate": [5, 5]})  # a click inside Start must not unlock typing
    with pytest.raises(Rejected):
        _perform(s, "type", {"text": text})
    assert ("type", text) not in s.actions


def test_listed_text_is_allowed():
    from loop import _perform
    from screen import FakeScreen

    s = FakeScreen()
    for text in ("Notepad", "Hello from ARVEX", "2+2"):
        _perform(s, "type", {"text": text})
    assert [a[1] for a in s.actions] == ["Notepad", "Hello from ARVEX", "2+2"]


def test_refusal_is_not_reported_as_done():
    from loop import run_task
    from screen import FakeScreen

    class Refusing(Client):
        def create(self, **kw):
            reply = super().create(**kw)
            reply.stop_reason = "refusal"
            return reply

    assert run_task("t", Refusing([DONE]), FakeScreen()).outcome == "refusal"


def test_old_screenshots_are_dropped():
    from loop import KEEP_IMAGES, _drop_old_images

    msgs = [
        {"role": "user", "content": [{"type": "tool_result", "content": [{"type": "image"}]}]}
        for _ in range(KEEP_IMAGES + 2)
    ]
    _drop_old_images(msgs)
    kept = [m for m in msgs if isinstance(m["content"][0]["content"], list)]
    assert len(kept) == KEEP_IMAGES


def test_wait_returns_at_once_after_esc():
    from loop import _perform
    from screen import FakeScreen

    stop = threading.Event()
    stop.set()
    _perform(FakeScreen(), "wait", {"duration": 5}, stop)


def test_coordinate_scaling():
    from screen import shot_size_for, to_real

    assert shot_size_for((1920, 1080)) == (1568, 882)
    assert shot_size_for((1280, 720)) == (1280, 720)
    assert to_real((784, 441), (1568, 882), (1920, 1080)) == (960, 540)
    assert to_real((9999, 9999), (1568, 882), (1920, 1080)) == (1919, 1079)


def test_cost_estimate():
    from loop import estimate_usd

    assert estimate_usd("claude-sonnet-5-5", 1_000_000, 100_000) == pytest.approx(4.5)


# The one exception (#1275): "open drum studio" opens the Air Drums page in a browser. One line, a file path, no import.
DRUM_PAGE_LINE = 'DRUM_PAGE = PROJECT_ROOT / "prototypes" / "air-drums" / "index.html"'


def test_nothing_in_arvex_imports_prototypes():
    for f in (SPIKE.parent.parent / "arvex").rglob("*.py"):
        lines = [ln for ln in f.read_text(encoding="utf-8").splitlines() if "prototypes" in ln]
        if f.relative_to(SPIKE.parent.parent).as_posix() == "arvex/skills/drum_studio.py":
            assert lines == [DRUM_PAGE_LINE], f
        else:
            assert not lines, f
