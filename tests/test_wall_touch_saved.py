"""The wall touchscreen's saved calibration by voice (#1946): calibrate once, "turn wall touch on" after a restart,
the wrong screen, a failed or abandoned calibration, and "is wall touch on?". Fake workers, temporary files (conftest
points wall_store.DEFAULT_PATH at one): no camera, no mouse."""

import asyncio
import json
from types import SimpleNamespace

from arvex import wall_store
from arvex.skills import SkillContext
from arvex.skills import wall_touch_voice as wtv
from arvex.wall_mode import WallMode

from .air_control_fakes import FakeMouse
from .test_wall_mode import CORNER_POINTS, DESK, calibrate
from .test_wall_touch import hand
from .test_wall_touch_voice import Air, Hub, run

DESK_RECT = (-1920, 0, 0, 1080)


def skill(monkeypatch):
    monkeypatch.setenv("ARVEX_WALL_TOUCH", "true")
    s = wtv.WallTouchSkill()
    s.setup(SkillContext())
    return s


def calibrated_once(monkeypatch):
    air = Air()
    assert run(skill(monkeypatch), "calibrate", air) == wtv.STARTED
    calibrate(air._worker.wall)
    return air


def test_a_good_calibration_is_saved_and_used_after_a_restart(monkeypatch):
    calibrated_once(monkeypatch)
    saved = json.loads(wall_store.DEFAULT_PATH.read_text(encoding="utf-8"))
    assert saved == {"v": 1, "corners": [list(c) for c in CORNER_POINTS], "screen": list(DESK_RECT)}

    air, hub = Air(), Hub()  # a restart: a new skill and a new Air Control

    async def on():
        said = await skill(monkeypatch).run(SkillContext(assistant=SimpleNamespace(skills=[air]), hub=hub), "on")
        await asyncio.sleep(0.01)
        return said

    assert asyncio.run(on()) == wtv.ON
    assert air._worker.wall.state == "touch" and hub.sent == [{"type": "wall", "state": "ready"}]  # no corner card
    mouse = FakeMouse()
    air._worker.wall.step(hand(0.50, 0.45, True), 1.0, mouse)
    air._worker.wall.step(hand(0.50, 0.45, False), 1.1, mouse)
    assert mouse.clicks == ["left"] and -1920 <= mouse.moves[-1][0] < 0
    assert run(skill(monkeypatch), "on", air) == wtv.ALREADY_ON


def test_on_with_nothing_saved_offers_to_calibrate_and_starts_nothing(monkeypatch):
    air = Air()
    assert run(skill(monkeypatch), "on", air) == wtv.NOT_CALIBRATED
    assert air._worker.wall is None


def test_on_with_a_calibration_for_another_screen_starts_nothing(monkeypatch):
    wall_store.save(wall_store.DEFAULT_PATH, CORNER_POINTS, (1920, 0, 3840, 1080))
    air = Air()
    assert run(skill(monkeypatch), "on", air) == wtv.SCREEN_GONE
    assert air._worker.wall is None


def test_a_failed_or_abandoned_calibration_leaves_the_old_file(monkeypatch):
    calibrated_once(monkeypatch)
    before = wall_store.DEFAULT_PATH.read_bytes()

    air = Air()
    run(skill(monkeypatch), "calibrate", air)
    for x in (0.1, 0.2, 0.3, 0.4):  # four corners in a line: rejected, back to the first corner
        air._worker.wall.step(hand(x, 0.5, True), 0.0, FakeMouse())
        air._worker.wall.step(hand(x, 0.5, False), 0.0, FakeMouse())
    assert wall_store.DEFAULT_PATH.read_bytes() == before

    wall = air._worker.wall
    for x, y in CORNER_POINTS[:3]:
        wall.step(hand(x, y, True), 0.0, FakeMouse())
        wall.step(hand(x, y, False), 0.0, FakeMouse())
    assert run(skill(monkeypatch), "off", air) == wtv.OFF
    wall.step(hand(0.25, 0.75, True), 0.0, FakeMouse())  # a frame still stepping after "off" finishes the shape
    assert wall_store.DEFAULT_PATH.read_bytes() == before


def test_wall_mode_given_saved_corners_skips_the_card_and_reports_new_ones():
    sent, kept = [], []
    assert WallMode(DESK, sent.append, corners=CORNER_POINTS).state == "touch"
    assert sent == [{"type": "wall", "state": "ready"}]
    mode = WallMode(DESK, sent.append, calibrated=kept.append)
    calibrate(mode)
    assert kept == [CORNER_POINTS]


def test_is_wall_touch_on_answers_each_state(monkeypatch):
    s = skill(monkeypatch)
    assert run(s, "ask", Air()) == wtv.IS_NOT_SET_UP
    assert run(s, "ask", Air(running=None)) == wtv.IS_NOT_SET_UP
    air = Air()
    run(s, "calibrate", air)
    assert run(s, "ask", air) == wtv.IS_CALIBRATING
    calibrate(air._worker.wall)
    assert run(s, "ask", air) == wtv.IS_ON
    run(s, "off", air)
    assert run(s, "ask", air) == wtv.IS_OFF
