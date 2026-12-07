"""Air Control worker (#1209), one frame at a time with a fake clock: the mouse, the modes and the glowing cursor."""

from arvex.aircursor import AirState

from .air_control_fakes import FakeMouse, build, stepper
from .test_airgestures import fist, hand


def test_index_finger_moves_the_cursor_and_a_pinch_clicks_once():
    worker, mouse, changes, clock, cursor = stepper()
    worker._step(hand(), clock.t)
    assert len(mouse.moves) == 1
    clock.t += 0.05
    worker._step(hand(0.1), clock.t)
    clock.t += 0.05
    worker._step(hand(), clock.t)
    assert mouse.clicks == ["left"]
    clock.t += 0.05
    worker._step(hand(), clock.t)
    assert mouse.clicks == ["left"]


def test_holding_a_pinch_never_repeats_clicks():
    worker, mouse, changes, clock, cursor = stepper()
    for _ in range(40):
        worker._step(hand(0.1), clock.t)
        clock.t += 0.05
    worker._step(hand(), clock.t)
    assert mouse.clicks == []


def test_thumb_and_middle_pinch_right_clicks_once():
    worker, mouse, changes, clock, cursor = stepper()
    worker._step(hand(1.0, right=0.1), clock.t)
    clock.t += 0.1
    worker._step(hand(1.0, right=0.1), clock.t)
    assert mouse.clicks == ["right"]


def test_nothing_touches_the_mouse_before_arm():
    worker, camera, hands, mouse, changes, cursor = build()
    worker._step(hand(), 1.0)
    worker._step(hand(0.1), 1.1)
    worker._step(hand(), 1.2)
    assert mouse.moves == [] and mouse.clicks == [] and cursor.states == []


def test_no_hand_for_over_a_second_stops_the_cursor_and_shows_nohand():
    worker, mouse, changes, clock, cursor = stepper()
    worker._step(hand(), clock.t)
    moved = len(mouse.moves)
    clock.t += 0.9
    worker._step(None, clock.t)
    assert worker.mode == "active"  # a short drop-out is ignored
    clock.t += 0.2
    worker._step(None, clock.t)
    assert worker.mode == "nohand" and ("nohand", "") in changes
    assert len(mouse.moves) == moved and mouse.clicks == []
    assert cursor.states[-1] == AirState("paused")  # the glowing cursor dims


def test_a_pinch_in_progress_when_the_hand_vanishes_never_clicks_when_it_returns():
    worker, mouse, changes, clock, cursor = stepper()
    worker._step(hand(0.1), clock.t)
    clock.t += 1.5
    worker._step(None, clock.t)
    clock.t += 0.1
    worker._step(hand(), clock.t)  # back, open hand
    assert mouse.clicks == []
    assert worker.mode == "active"  # nohand resumes by itself


def test_a_held_fist_pauses_and_only_the_voice_resumes():
    worker, mouse, changes, clock, cursor = stepper()
    for _ in range(12):
        worker._step(fist(), clock.t)
        clock.t += 0.06
    assert worker.mode == "paused" and ("paused", "fist") in changes
    moved = len(mouse.moves)
    worker._step(hand(), clock.t)  # an open hand does not restart it
    assert worker.mode == "paused" and len(mouse.moves) == moved
    worker.set_paused(False)
    clock.t += 0.1
    worker._step(hand(), clock.t)
    assert worker.mode == "active" and len(mouse.moves) == moved + 1


def test_voice_pause_stops_moves_and_clicks_and_dims_the_cursor():
    worker, mouse, changes, clock, cursor = stepper()
    worker.set_paused(True)
    worker._step(hand(0.1), clock.t)
    worker._step(hand(), clock.t + 0.1)
    assert mouse.moves == [] and mouse.clicks == [] and worker.mode == "paused"
    assert cursor.states[-1] == AirState("paused")


def test_a_pause_and_no_hand_dim_the_cursor_once_not_every_frame():
    worker, mouse, changes, clock, cursor = stepper()
    worker._step(hand(), clock.t)
    worker.set_paused(True)
    for _ in range(30):
        clock.t += 0.03
        worker._step(hand(), clock.t)
    assert cursor.states.count(AirState("paused")) == 1
    worker.set_paused(False)
    worker._step(hand(), clock.t)
    for _ in range(60):
        clock.t += 0.03
        worker._step(None, clock.t)
    assert worker.mode == "nohand" and cursor.states.count(AirState("paused")) == 2


def test_the_glowing_cursor_shows_active_and_the_ring_while_pinching():
    worker, mouse, changes, clock, cursor = stepper()
    worker._step(hand(), clock.t)
    assert cursor.states[-1] == AirState("active")
    worker._step(hand(0.1), clock.t + 0.05)
    assert cursor.states[-1] == AirState("active", "left")
    worker._step(hand(), clock.t + 0.1)  # the click frame still shows the ring once
    assert cursor.states[-1] == AirState("active", "left")
    worker._step(hand(), clock.t + 0.15)
    assert cursor.states[-1] == AirState("active")
    worker._step(hand(1.0, right=0.1), clock.t + 0.2)
    assert cursor.states[-1] == AirState("active", "right")


def test_a_refused_move_stops_with_blocked():
    worker, mouse, changes, clock, cursor = stepper(mouse=FakeMouse(move_ok=False))
    worker._step(hand(), clock.t)
    assert worker._stop.is_set() and worker._reason == "blocked"


def test_a_refused_click_stops_with_blocked():
    worker, mouse, changes, clock, cursor = stepper(mouse=FakeMouse(click_ok=False))
    worker._step(hand(0.1), clock.t)
    worker._step(hand(), clock.t + 0.1)
    assert worker._reason == "blocked"


def test_arm_after_a_stop_never_reports_active():
    worker, camera, hands, mouse, changes, cursor = build()
    worker._set_mode("warming")
    worker.stop("camera lost")  # the worker is stopping but hasn't reported "off" yet
    worker.arm()
    assert worker.mode == "warming" and ("active", "") not in changes
    worker._finish(camera, hands)
    assert changes[-1] == ("off", "camera lost")
    assert cursor.states[-1] is None and cursor.stopped == 1
