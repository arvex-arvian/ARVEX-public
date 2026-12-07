"""Which screen a flick or "throw it left" points at (#1210). Pure geometry, no Windows."""

import pytest

from arvex.monitors import DIRECTIONS, Monitor, screen_toward

LEFT, RIGHT = Monitor(1, 0, 0, 1920, 1080), Monitor(2, 1920, 0, 1920, 1080)
TOP, LAPTOP = Monitor(1, 0, 0, 2560, 1440, primary=True), Monitor(2, 320, 1440, 1920, 1080, scale=1.5)


def test_side_by_side():
    both = [LEFT, RIGHT]
    assert screen_toward(both, LEFT, DIRECTIONS["right"]) is RIGHT
    assert screen_toward(both, RIGHT, DIRECTIONS["left"]) is LEFT
    assert screen_toward(both, LEFT, DIRECTIONS["left"]) is None  # nothing that way: nothing moves
    assert screen_toward(both, LEFT, DIRECTIONS["up"]) is None


def test_monitor_above_a_laptop_flick_down_is_the_laptop_and_up_the_monitor():
    both = [TOP, LAPTOP]
    assert screen_toward(both, TOP, DIRECTIONS["down"]) is LAPTOP  # y grows downward
    assert screen_toward(both, LAPTOP, DIRECTIONS["up"]) is TOP
    assert screen_toward(both, TOP, DIRECTIONS["up"]) is None


def test_a_diagonal_screen_is_missed_outside_60_degrees():
    low = Monitor(2, 1920, 4000, 1920, 1080)  # centre is about 64 degrees below "right"
    assert screen_toward([LEFT, low], LEFT, DIRECTIONS["right"]) is None
    assert screen_toward([LEFT, low], LEFT, DIRECTIONS["down"]) is low  # but it is inside the cone of "down"


def test_a_screen_at_45_degrees_is_inside_the_cone():
    corner = Monitor(2, 1920, 1080, 1920, 1080)
    assert screen_toward([LEFT, corner], LEFT, (1, 0)) is corner


def test_nearer_and_straighter_wins_when_two_screens_are_in_the_cone():
    near, straight = Monitor(2, 1920, 0, 1920, 1080), Monitor(3, 3840, 0, 1920, 1080)
    high = Monitor(4, 1920, -900, 1920, 1080)
    assert screen_toward([LEFT, straight, near], LEFT, (1, 0)) is near
    assert screen_toward([LEFT, near, high], LEFT, (1, 0)) is near  # equally near but not as straight
    assert screen_toward([LEFT, high, near], LEFT, (1, -1)) is high


def test_a_single_screen_has_nowhere_to_go():
    assert screen_toward([LEFT], LEFT, (1, 0)) is None
    assert screen_toward([], LEFT, (1, 0)) is None


@pytest.mark.parametrize("vector", [(0, 0), (float("nan"), 1), (float("inf"), 0)])
def test_a_zero_or_broken_vector_points_nowhere(vector):
    assert screen_toward([LEFT, RIGHT], LEFT, vector) is None


def test_the_length_of_the_vector_does_not_change_the_cone():
    both = [LEFT, RIGHT]
    assert screen_toward(both, LEFT, (0.001, 0)) is RIGHT and screen_toward(both, LEFT, (900, 0)) is RIGHT
    assert screen_toward(both, LEFT, (1, 2)) is None and screen_toward(both, LEFT, (100, 200)) is None
