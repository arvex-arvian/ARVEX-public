"""The wall touchscreen inside Air Control (#2166): calibration by pinching the four corners, then touch to click, and
the hand-off with the Air Control loop. The voice switch and face card are in test_wall_touch_voice.py. Made-up hand
points and a fake mouse: no camera, no mouse."""

import threading
from types import SimpleNamespace

from arvex.wall_mode import WallMode

from .air_control_fakes import FakeMouse, stepper
from .test_airgestures import fist
from .test_wall_touch import hand

DESK = SimpleNamespace(left=-1920, top=0, width=1920, height=1080)
CORNER_POINTS = [(0.30, 0.20), (0.70, 0.20), (0.80, 0.70), (0.20, 0.70)]


def calibrate(mode):
    for x, y in CORNER_POINTS:
        mode.step(hand(x, y, True), 0.0, FakeMouse())
        mode.step(hand(x, y, False), 0.0, FakeMouse())


def test_calibration_asks_each_corner_and_one_long_pinch_is_one_corner():
    sent = []
    mode = WallMode(DESK, sent.append)
    assert sent[-1] == {"type": "wall", "state": "corner", "corner": "top-left", "n": 1}
    for _ in range(5):  # held: still the first corner
        mode.step(hand(0.30, 0.20, True), 0.0, FakeMouse())
    assert len(mode.cal.points) == 1 and sent[-1]["corner"] == "top-right"
    mode.step(hand(0.30, 0.20, False), 0.0, FakeMouse())
    for x, y in CORNER_POINTS[1:]:
        mode.step(hand(x, y, True), 0.0, FakeMouse())
        mode.step(hand(x, y, False), 0.0, FakeMouse())
    assert mode.state == "touch" and sent[-1] == {"type": "wall", "state": "ready"}


def test_a_bad_calibration_starts_again_and_says_why():
    sent = []
    mode = WallMode(DESK, sent.append)
    for x in (0.1, 0.2, 0.3, 0.4):  # four corners in a line
        mode.step(hand(x, 0.5, True), 0.0, FakeMouse())
        mode.step(hand(x, 0.5, False), 0.0, FakeMouse())
    # one message, so the card keeps the reason on screen with the first target instead of replacing it at once
    assert sent[-1]["state"] == "corner" and sent[-1]["corner"] == "top-left" and mode.state == "calibrating"
    assert "touch the four corners again" in sent[-1]["message"]
    assert all(m["state"] != "error" for m in sent)


def test_nothing_reaches_the_face_after_off():
    sent = []
    mode = WallMode(DESK, sent.append)
    mode.close()
    mode.step(hand(0.30, 0.20, True), 0.0, FakeMouse())  # a frame the worker thread was still stepping
    assert sent[-1] == {"type": "wall", "state": "off"} and len(mode.cal.points) == 1


def test_a_quick_pinch_on_the_wall_clicks_there_on_the_right_screen():
    mode = WallMode(DESK, lambda m: None)
    calibrate(mode)
    mouse = FakeMouse()
    mode.step(hand(0.50, 0.45, True), 1.0, mouse)
    mode.step(hand(0.50, 0.45, False), 1.1, mouse)
    assert mouse.clicks == ["left"]
    x, y = mouse.moves[-1]
    assert -1920 <= x < 0 and 0 <= y < 1080  # the screen at the left, offset by its own position


def test_a_refused_mouse_makes_air_control_stop():
    mode = WallMode(DESK, lambda m: None)
    calibrate(mode)
    assert mode.step(hand(0.5, 0.45, True), 1.0, FakeMouse(move_ok=False)) is False


def test_air_control_hands_its_frames_to_the_wall_and_a_fist_still_pauses():
    worker, mouse, changes, clock, cursor = stepper()
    sent = []
    worker.wall = WallMode(DESK, sent.append)
    worker._step(hand(0.30, 0.20, True), clock.t)
    assert mouse.moves == [] and len(worker.wall.cal.points) == 1  # the air mouse didn't move
    for _ in range(12):
        worker._step(fist(), clock.t)
        clock.t += 0.06
    assert worker._paused
    worker.stop("voice")
    assert worker.wall is None and sent[-1] == {"type": "wall", "state": "off"}


def test_a_short_fist_on_the_wall_never_moves_or_clicks_the_air_mouse():
    worker, mouse, changes, clock, cursor = stepper()
    worker.wall = WallMode(DESK, lambda m: None)
    calibrate(worker.wall)
    for _ in range(6):  # 0.3 s: not yet the 0.5 s pause
        worker._step(fist(), clock.t)
        clock.t += 0.06
    assert mouse.moves == [] and mouse.clicks == [] and not worker._paused


def test_air_control_stopping_on_its_own_thread_hides_the_card():
    worker, mouse, changes, clock, cursor = stepper()
    sent = []
    worker.wall = WallMode(DESK, sent.append)
    thread = threading.Thread(target=worker.stop, args=("blocked",))  # e.g. the mouse refused, on the worker
    thread.start()
    thread.join(2)
    assert worker.wall is None and sent[-1] == {"type": "wall", "state": "off"}


def test_after_wall_touch_off_the_air_mouse_knows_the_hand_was_just_there():
    worker, mouse, changes, clock, cursor = stepper()
    worker.wall = WallMode(DESK, lambda m: None)
    clock.t += 5.0
    worker._step(hand(0.30, 0.20, False), clock.t)
    worker.wall = None  # "wall touch off"
    clock.t += 0.1
    worker._step(None, clock.t)
    assert worker.mode != "nohand"
