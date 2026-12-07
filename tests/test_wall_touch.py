"""Wall touchscreen (#1946): the 4-corner calibration and touch gestures, with made-up hand points (no camera)."""

import pytest

from arvex.wall_touch import CORNERS, Calibration, CalibrationError, WallTouch, homography

WRIST = (0.5, 0.95)


def hand(x, y, pinched):
    pts = [WRIST] * 21
    pts[9] = (0.5, 0.75)  # middle knuckle: hand size 0.2
    pts[8] = (x, y)
    pts[4] = (x + (0.02 if pinched else 0.15), y)
    return pts


def calibrated(width=1920, height=1080):
    """The camera sees the wall as a tilted quad (wider at the bottom), as a webcam above a wall would."""
    cal = Calibration(width, height)
    said = [cal.next_corner]
    for corner in [(0.30, 0.20), (0.70, 0.20), (0.80, 0.70), (0.20, 0.70)]:
        said.append(cal.add(corner))
    assert said == [*CORNERS, None]
    return cal


def test_the_corners_map_to_the_screen_corners_and_the_middle_to_the_middle():
    cal = calibrated()
    assert cal.to_screen((0.30, 0.20)) == (0.0, 0.0)
    assert cal.to_screen((0.80, 0.70)) == (1919.0, 1079.0)
    mid = cal.to_screen((0.50, 0.45))  # the diagonals cross here
    assert abs(mid[0] - 959.5) < 1 and mid[1] > 400  # perspective: the middle of the picture is lower on the wall


def test_off_the_surface_is_nothing():
    cal = calibrated()
    assert cal.to_screen((0.05, 0.05)) is None and cal.to_screen((0.95, 0.9)) is None


def test_bad_calibration():
    with pytest.raises(CalibrationError):
        homography([(0, 0), (1, 1), (2, 2), (3, 3)], [(0, 0), (1, 0), (1, 1), (0, 1)])
    with pytest.raises(CalibrationError):
        Calibration(10, 10).to_screen((0.5, 0.5))
    cal = calibrated()
    with pytest.raises(CalibrationError):
        cal.add((0.5, 0.5))


def test_a_quick_pinch_in_place_is_a_tap():
    touch = WallTouch(calibrated())
    assert [t.kind for t in touch.update(hand(0.5, 0.45, True), 0.0)] == ["down"]
    assert touch.update(hand(0.5, 0.45, True), 0.1) == []
    kinds = [t.kind for t in touch.update(hand(0.5, 0.45, False), 0.2)]
    assert kinds == ["up", "tap"]


def test_a_pinch_that_moves_is_a_drag_and_no_tap():
    touch = WallTouch(calibrated())
    touch.update(hand(0.40, 0.45, True), 0.0)
    moves = touch.update(hand(0.55, 0.45, True), 0.1)
    assert [t.kind for t in moves] == ["move"] and moves[0].at[0] > 900
    assert [t.kind for t in touch.update(hand(0.55, 0.45, False), 0.2)] == ["up"]


def test_a_slow_hold_is_not_a_tap_and_leaving_the_wall_lifts_the_finger():
    touch = WallTouch(calibrated())
    touch.update(hand(0.5, 0.45, True), 0.0)
    assert [t.kind for t in touch.update(hand(0.5, 0.45, False), 1.0)] == ["up"]
    touch.update(hand(0.5, 0.45, True), 2.0)
    assert touch.update(hand(0.02, 0.02, True), 2.1) == []  # off the surface: a short grace first
    assert [t.kind for t in touch.update(hand(0.02, 0.02, True), 2.4)] == ["up"]
    assert touch.update(None, 2.5) == []


def test_a_drag_survives_a_dropped_frame():
    touch = WallTouch(calibrated())
    touch.update(hand(0.40, 0.45, True), 0.0)
    touch.update(hand(0.55, 0.45, True), 0.1)
    assert touch.update(None, 0.15) == []  # MediaPipe lost the hand for one frame
    assert [t.kind for t in touch.update(hand(0.56, 0.45, True), 0.2)] == ["move"]
    assert touch.update(None, 0.25) == []
    assert [t.kind for t in touch.update(None, 0.6)] == ["up"]  # gone for good


def test_jitter_within_air_controls_click_drift_is_still_a_tap():
    touch = WallTouch(calibrated())
    touch.update(hand(0.500, 0.45, True), 0.0)
    assert touch.update(hand(0.508, 0.45, True), 0.1) == []  # about 28 px on the wall: fingertip jitter
    assert [t.kind for t in touch.update(hand(0.508, 0.45, False), 0.2)] == ["up", "tap"]


def test_a_failed_calibration_starts_over():
    cal = Calibration(1920, 1080)
    for corner in [(0.30, 0.20), (0.50, 0.20), (0.70, 0.20)]:
        cal.add(corner)
    with pytest.raises(CalibrationError):
        cal.add((0.20, 0.70))  # three corners in a line
    assert cal.points == [] and cal.next_corner == "top-left"
    for corner in [(0.30, 0.20), (0.70, 0.20), (0.80, 0.70), (0.20, 0.70)]:
        cal.add(corner)
    assert cal.to_screen((0.30, 0.20)) == (0.0, 0.0)


@pytest.mark.parametrize(
    "corners",
    [
        [(0.30, 0.20), (0.70, 0.20), (0.20, 0.70), (0.80, 0.70)],  # bottom two touched in the wrong order
        [(0.30, 0.20), (0.20, 0.70), (0.80, 0.70), (0.70, 0.20)],  # counter-clockwise: the picture would be mirrored
        [(0.30, 0.20), (0.70, 0.20), (0.80, 0.70), (0.31, 0.21)],  # last corner nearly on the first
        [(0.30, 0.20), (0.70, 0.20), (0.80, 0.70), (0.54, 0.45)],  # three nearly in a line
    ],
)
def test_a_crossed_or_flat_quad_is_refused(corners):
    cal = Calibration(1920, 1080)
    for corner in corners[:3]:
        cal.add(corner)
    with pytest.raises(CalibrationError):
        cal.add(corners[3])
    assert cal.next_corner == "top-left"


def test_corners_can_be_given_up_front():
    corners = [(0.30, 0.20), (0.70, 0.20), (0.80, 0.70), (0.20, 0.70)]
    cal = Calibration(1920, 1080, points=corners)
    assert cal.next_corner is None and cal.to_screen((0.30, 0.20)) == (0.0, 0.0)
    assert cal == Calibration(1920, 1080, points=corners) and "_h" not in repr(cal)
