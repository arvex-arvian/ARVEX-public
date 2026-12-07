"""Spike tests: python -m pytest prototypes/air-control/test_gestures.py (not in the main suite)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gestures import Gestures, Rect, desktop_of, place_on, throw_target, to_screen  # noqa: E402

MONITOR = Rect(0, 0, 2560, 1440)
LAPTOP = Rect(320, 1440, 2240, 2520)  # below the monitor, like Dilshan's desk in the reel
SIDE = Rect(2560, 0, 3640, 1920)


def hand(pinch: float = 1.0, right: float = 1.0) -> list[tuple[float, float]]:
    """21 points with wrist-to-knuckle = 0.2 and the thumb `pinch` x hand-size from the index tip."""
    pts = [(0.5, 0.5)] * 21
    pts[0] = (0.5, 0.7)
    pts[9] = (0.5, 0.5)
    pts[8] = (0.5, 0.3)
    pts[4] = (0.5 + 0.2 * pinch, 0.3)
    pts[12] = (0.5 + 0.2 * pinch - 0.2 * right, 0.3) if right < 1.0 else (0.9, 0.9)
    return pts


def test_maps_the_active_box_to_the_whole_desktop_mirrored():
    d = desktop_of([MONITOR, LAPTOP])
    x, y = to_screen(0.85, 0.10, d)  # mirrored: right of the camera = left of the screen
    assert (round(x), round(y)) == (d.left, d.top)
    x, y = to_screen(0.0, 1.0, d)
    assert (round(x), round(y)) == (d.right - 1, d.bottom - 1)


def test_quick_pinch_clicks():
    g = Gestures(screen_width=2560)
    assert g.update(hand(), (100, 100), 0.0) == []
    g.update(hand(0.1), (100, 100), 0.05)
    events = g.update(hand(), (102, 101), 0.15)
    assert [e.kind for e in events] == ["click"]


def test_hold_grabs_then_slow_release_drops():
    g = Gestures(screen_width=2560)
    g.update(hand(0.1), (100, 100), 0.0)
    assert [e.kind for e in g.update(hand(0.1), (100, 100), 0.4)] == ["grab"]
    assert [e.kind for e in g.update(hand(0.1), (130, 100), 0.6)] == ["drag"]
    assert [e.kind for e in g.update(hand(), (131, 100), 0.9)] == ["drop"]


def test_flick_down_throws():
    g = Gestures(screen_width=2560)
    g.update(hand(0.1), (1200, 600), 0.0)
    g.update(hand(0.1), (1200, 600), 0.4)
    g.update(hand(0.1), (1200, 700), 0.45)
    g.update(hand(0.1), (1200, 1400), 0.5)
    (e,) = g.update(hand(), (1200, 1400), 0.5)
    assert e.kind == "throw" and e.direction[1] > 0.9


def test_losing_the_hand_drops_a_held_window():
    g = Gestures(screen_width=2560)
    g.update(hand(0.1), (100, 100), 0.0)
    g.update(hand(0.1), (100, 100), 0.4)
    assert [e.kind for e in g.update(None, (100, 100), 0.5)] == ["drop"]
    assert not g.grabbing


def test_flick_picks_the_screen_in_that_direction():
    screens = [MONITOR, LAPTOP, SIDE]
    assert throw_target(screens, MONITOR, (0.0, 1.0)) == LAPTOP
    assert throw_target(screens, MONITOR, (1.0, 0.0)) == SIDE
    assert throw_target(screens, MONITOR, (-1.0, 0.0)) is None


def test_thrown_window_keeps_its_spot_and_fits_the_smaller_screen():
    r = place_on(Rect(0, 0, 2560, 1440), MONITOR, LAPTOP)
    assert (r.width, r.height) == (LAPTOP.width, LAPTOP.height)
    r = place_on(Rect(1280, 720, 2080, 1320), MONITOR, LAPTOP)
    assert LAPTOP.left <= r.left and r.right <= LAPTOP.right and r.bottom <= LAPTOP.bottom
