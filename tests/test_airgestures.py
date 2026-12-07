"""Air Control gesture logic (#1209): pure maths, no camera. Ported from the spike's tests, plus the click rules."""

from arvex.airgestures import (
    FIST_SECONDS,
    HOLD_SECONDS,
    FistHold,
    Gestures,
    Rect,
    Smoother,
    is_fist,
    to_screen,
)

DESK = Rect(0, 0, 2560, 1440)


def hand(pinch: float = 1.0, right: float = 1.0) -> list[tuple[float, float]]:
    """21 points with wrist-to-knuckle = 0.2 and the thumb `pinch` x hand-size from the index tip.
    `right` is the same for the middle finger: 1.0 = open."""
    pts = [(0.5, 0.5)] * 21
    pts[0] = (0.5, 0.7)
    pts[9] = (0.5, 0.5)
    pts[8] = (0.5, 0.3)
    pts[4] = (0.5 + 0.2 * pinch, 0.3)
    pts[12] = (0.5 + 0.2 * pinch - 0.2 * right, 0.3) if right < 1.0 else (0.9, 0.9)
    return pts


def fist() -> list[tuple[float, float]]:
    pts = hand()
    for tip in (8, 12, 16, 20):
        pts[tip] = (0.5, 0.65)  # curled in, nearer the wrist than the finger's middle joint
    return pts


def kinds(events) -> list[str]:
    return [e.kind for e in events]


def test_maps_the_active_box_to_the_whole_desktop_mirrored():
    x, y = to_screen(0.85, 0.10, DESK)  # mirrored: the right of the camera is the left of the screen
    assert (round(x), round(y)) == (0, 0)
    x, y = to_screen(0.0, 1.0, DESK)  # outside the box clamps to the edge
    assert (round(x), round(y)) == (2559, 1439)


def test_smoother_is_steady_when_still_and_quick_when_moving():
    s = Smoother()
    s((100, 100))
    still = s((101, 100))
    assert 100 < still[0] < 100.5
    jump = s((400, 100))
    assert jump[0] > 250


def test_quick_pinch_clicks_once_on_release():
    g = Gestures(screen_width=2560)
    assert g.update(hand(), (100, 100), 0.0) == []
    assert g.update(hand(0.1), (100, 100), 0.05) == []  # nothing yet: the click comes when the pinch opens
    assert kinds(g.update(hand(), (102, 101), 0.15)) == ["click"]
    assert g.update(hand(), (102, 101), 0.2) == []


def test_holding_a_pinch_never_clicks_or_repeats():
    g = Gestures(screen_width=2560)
    g.update(hand(0.1), (100, 100), 0.0)
    for i in range(1, 30):
        assert g.update(hand(0.1), (100, 100), i * 0.1) == []
    assert g.update(hand(), (100, 100), 3.2) == []  # released after the hold: no click


def test_a_pinch_just_over_the_hold_time_is_not_a_click():
    g = Gestures(screen_width=2560)
    g.update(hand(0.1), (100, 100), 0.0)
    assert g.update(hand(), (100, 100), HOLD_SECONDS + 0.05) == []


def test_a_pinch_that_drags_far_is_not_a_click():
    g = Gestures(screen_width=2560)
    g.update(hand(0.1), (100, 100), 0.0)
    assert g.update(hand(), (600, 100), 0.2) == []


def test_wobble_between_the_two_pinch_thresholds_does_not_end_the_pinch():
    g = Gestures(screen_width=2560)
    g.update(hand(0.1), (100, 100), 0.0)
    assert g.update(hand(0.35), (100, 100), 0.1) == []  # between PINCH_ON and PINCH_OFF
    assert kinds(g.update(hand(), (100, 100), 0.2)) == ["click"]


def test_middle_pinch_right_clicks_once_while_held():
    g = Gestures(screen_width=2560)
    assert kinds(g.update(hand(1.0, right=0.1), (100, 100), 0.0)) == ["right_click"]
    for i in range(1, 20):
        assert g.update(hand(1.0, right=0.1), (100, 100), i * 0.1) == []
    g.update(hand(), (100, 100), 3.0)  # opened
    assert kinds(g.update(hand(1.0, right=0.1), (100, 100), 3.1)) == ["right_click"]


def test_no_hand_ends_a_pinch_without_a_click():
    g = Gestures(screen_width=2560)
    g.update(hand(0.1), (100, 100), 0.0)
    assert g.update(None, (100, 100), 0.1) == []
    assert not g.pinched
    assert g.update(hand(), (100, 100), 0.2) == []  # coming back with an open hand clicks nothing


def test_a_fist_never_clicks():
    pts = fist()
    pts[4] = (0.5, 0.31)  # thumb tucked right against the curled index: looks like a pinch
    g = Gestures(screen_width=2560)
    assert is_fist(pts)
    assert g.update(pts, (100, 100), 0.0) == []
    assert not g.pinched and not g.right_pinched


def test_open_hand_is_not_a_fist():
    assert not is_fist(hand())
    assert not is_fist(hand(0.1))


def test_fist_must_be_held_and_a_break_restarts_it():
    f = FistHold()
    assert not f.update(True, 0.0)
    assert not f.update(True, FIST_SECONDS - 0.1)
    assert f.update(True, FIST_SECONDS)
    assert not f.update(False, 1.0)
    assert not f.update(True, 1.1)  # started again
