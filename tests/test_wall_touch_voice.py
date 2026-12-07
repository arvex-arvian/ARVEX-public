"""The wall touchscreen's voice switch (#2166): off by default, only inside a running Air Control, the face's screen
on two monitors, and the face card. Split from test_wall_mode.py. Fakes only: no camera, no mouse."""

import asyncio
import logging
from types import SimpleNamespace

import pytest

from arvex.monitors import Monitor
from arvex.skills import SkillContext
from arvex.skills import wall_touch_voice as wtv
from arvex.wall_mode import WallMode

from .air_control_fakes import FakeMouse, stepper
from .test_wall_mode import DESK, calibrate
from .test_wall_touch import hand


class Air:
    name = "air_control"

    def __init__(self, running=True):
        self._worker = SimpleNamespace(running=running, desktop=DESK, wall=None) if running is not None else None


class Hub:
    def __init__(self):
        self.sent = []

    async def broadcast(self, message):
        self.sent.append(message)


@pytest.mark.parametrize("said,want", [
    ("calibrate the wall", "calibrate"), ("calibrate the wall touchscreen", "calibrate"),
    ("set up the wall", "calibrate"), ("recalibrate the wall", "calibrate"),
    ("turn wall touch on", "on"), ("wall touch on", "on"), ("start wall touch", "on"),
    ("ARVEX, turn on the wall screen please", "on"),
    ("wall touch off", "off"), ("turn the wall screen off", "off"),
    ("is wall touch on?", "ask"), ("is the wall touch running", "ask"), ("is wall touch calibrated", "ask"),
    ("paint the wall", None), ("turn air control on", None), ("turn the wall light on", None),
    ("what is wall touch", None), ("don't turn wall touch on", None), ("turn wall touch on tomorrow", None),
    ("touch the wall", None), ("turn the wall on", None), ("is the wall screen dusty", None),
    ("how does wall touch work", None), ("calibrate the camera", None),
])
def test_match(said, want):
    assert wtv.WallTouchSkill().match(said) == want


def run(skill, request, air, hub=None, screens=None):
    ctx = SkillContext(assistant=SimpleNamespace(skills=[air], screens=screens), hub=hub)
    return asyncio.run(skill.run(ctx, request))


MAIN = Monitor(1, 0, 0, 1920, 1080, primary=True)
PROJECTOR = Monitor(2, 1920, 0, 1920, 1080)
WIDE = SimpleNamespace(left=0, top=0, width=3840, height=1080)  # Air Control's box around both


def screens(face):
    return SimpleNamespace(plan=SimpleNamespace(face=face, black=(), monitors=(MAIN, PROJECTOR)))


def started(monkeypatch, layout):
    monkeypatch.setenv("ARVEX_WALL_TOUCH", "true")
    skill, air = wtv.WallTouchSkill(), Air()
    air._worker.desktop = WIDE
    skill.setup(SkillContext())
    assert run(skill, "calibrate", air, screens=layout) == wtv.STARTED
    return air._worker.wall


def test_two_monitors_the_middle_of_the_wall_clicks_the_middle_of_the_face_screen(monkeypatch):
    wall = started(monkeypatch, screens(PROJECTOR))
    calibrate(wall)
    mouse = FakeMouse()
    # the middle of the four calibrated corners, quick pinch
    wall.step(hand(0.50, 0.45, True), 1.0, mouse)
    wall.step(hand(0.50, 0.45, False), 1.1, mouse)
    x, y = mouse.moves[-1]
    assert mouse.clicks == ["left"]
    assert 1920 <= x < 3840 and abs(x - 2880) < 200 and abs(y - 540) < 200  # the projector, not the seam at 1920


def test_no_face_on_this_pc_uses_the_main_display_and_an_unknown_layout_the_whole_desktop(monkeypatch):
    assert started(monkeypatch, screens(None)).desktop == wtv.Rect(0, 0, 1920, 1080)
    assert started(monkeypatch, None).desktop is WIDE  # one screen, or the layout couldn't be read


def test_a_card_message_that_fails_is_logged_not_lost(monkeypatch, caplog):
    class Broken:
        async def broadcast(self, message):
            raise ValueError("boom")

    async def go():
        send = wtv._sender(Broken(), asyncio.get_running_loop())
        send({"type": "wall", "state": "off"})
        for _ in range(5):
            await asyncio.sleep(0)

    with caplog.at_level(logging.WARNING, logger=wtv.__name__):
        asyncio.run(go())
    assert "wall card message failed (ValueError)" in caplog.text


def test_wall_touch_off_with_a_finger_down_hands_back_to_the_air_mouse():
    worker, mouse, changes, clock, cursor = stepper()
    worker.wall = WallMode(DESK, lambda m: None)
    calibrate(worker.wall)
    worker._step(hand(0.50, 0.45, True), clock.t)  # the finger is down on the wall
    wall_moves = len(mouse.moves)
    assert run(wtv.WallTouchSkill(), "off", SimpleNamespace(name="air_control", _worker=worker)) == wtv.OFF
    clock.t += 0.06
    worker._step(hand(0.50, 0.45, False), clock.t)  # the lift goes to the air mouse: no wall tap
    assert worker.wall is None and mouse.clicks == [] and len(mouse.moves) == wall_moves + 1


def test_off_by_default(monkeypatch):
    monkeypatch.delenv("ARVEX_WALL_TOUCH", raising=False)
    skill = wtv.WallTouchSkill()
    skill.setup(SkillContext())
    assert run(skill, "calibrate", Air()) == wtv.DISABLED
    assert run(skill, "on", Air()) == wtv.DISABLED
    assert [wtv.WallTouchSkill().tier_for(r).name for r in ("calibrate", "on", "off", "ask")] == [
        "CONFIRM", "CONFIRM", "SAFE", "SAFE"]


def test_needs_air_control_on_and_never_opens_the_camera(monkeypatch):
    monkeypatch.setenv("ARVEX_WALL_TOUCH", "on")
    skill = wtv.WallTouchSkill()
    skill.setup(SkillContext())
    for request in ("calibrate", "on"):
        assert run(skill, request, Air(running=None)) == wtv.NEEDS_AIR
        assert run(skill, request, Air(running=False)) == wtv.NEEDS_AIR


def test_on_shows_the_first_corner_and_off_hides_it(monkeypatch):
    monkeypatch.setenv("ARVEX_WALL_TOUCH", "on")
    skill, air, hub = wtv.WallTouchSkill(), Air(), Hub()
    skill.setup(SkillContext())

    async def both():
        ctx = SkillContext(assistant=SimpleNamespace(skills=[air]), hub=hub)
        said = await skill.run(ctx, "calibrate")
        await asyncio.sleep(0.01)
        off = await skill.run(ctx, "off")
        await asyncio.sleep(0.01)
        return said, off

    said, off = asyncio.run(both())
    assert said == wtv.STARTED and off == wtv.OFF and air._worker.wall is None
    assert hub.sent[0]["corner"] == "top-left" and hub.sent[-1] == {"type": "wall", "state": "off"}
    assert run(skill, "off", air) == wtv.NOT_ON


def test_the_face_draws_the_card_from_the_wall_message():
    from pathlib import Path

    web = Path(__file__).resolve().parents[1] / "web"
    assert 'case "wall"' in (web / "app-messages.js").read_text(encoding="utf-8")
    page = (web / "index.html").read_text(encoding="utf-8")
    assert page.index("/static/wall-card.js") < page.index("/static/app-messages.js")
    card = (web / "wall-card.js").read_text(encoding="utf-8")
    assert "innerHTML" not in card and "hasOwnProperty.call(SPOTS" in card
