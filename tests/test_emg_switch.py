"""Muscle-signal switch (#1933): made-up sensor streams, no hardware. Twitches and noise never count; only a
deliberate clench does, and a double clench is told apart from a single one."""

import pytest

from arvex.emg_switch import DOUBLE_GAP, REFRACTORY, CalibrationError, Levels, Switch, calibrate

LEVELS = Levels(on=0.5, off=0.3)
STEP = 0.01  # 100 samples a second


def stream(switch, shape, start=0.0):
    """shape: (level, seconds) pieces; returns [(time, event)]."""
    t, events = start, []
    for level, seconds in shape:
        for _ in range(round(seconds / STEP)):
            t = round(t + STEP, 4)
            events += [(t, e) for e in switch.update(level, t)]
    return events, t


def test_calibration_sits_between_rest_and_clench():
    levels = calibrate([0.05] * 50 + [0.4], [0.8] * 30)
    assert 0.05 < levels.off < levels.on < 0.8
    with pytest.raises(CalibrationError):
        calibrate([0.1] * 50, [0.12] * 50)  # no clear difference
    with pytest.raises(CalibrationError):
        calibrate([0.1] * 3, [0.8] * 3)


def test_a_clench_is_a_single_after_the_double_window():
    events, _ = stream(Switch(LEVELS), [(0.0, 0.2), (0.8, 0.3), (0.0, DOUBLE_GAP + 0.2)])
    assert [e for _, e in events] == ["single"]


def test_two_clenches_close_together_are_a_double():
    events, _ = stream(Switch(LEVELS), [(0.0, 0.2), (0.8, 0.25), (0.0, 0.2), (0.8, 0.25), (0.0, 1.0)])
    assert [e for _, e in events] == ["double"]


def test_a_twitch_noise_and_a_long_hold_are_not_gestures():
    events, _ = stream(Switch(LEVELS), [(0.0, 0.2), (0.9, 0.05), (0.0, 1.0)])  # a twitch
    assert events == []
    events, _ = stream(Switch(LEVELS), [(0.0, 0.2), (0.8, 3.0), (0.0, 1.0)])  # a held jaw
    assert events == []
    events, _ = stream(Switch(LEVELS), [(0.0, 0.2), (0.45, 1.0), (0.0, 1.0)])  # never reaches "on"
    assert events == []


def test_nothing_while_arvex_speaks_and_a_rest_after_each_gesture():
    switch = Switch(LEVELS)
    switch.muted = True
    events, t = stream(switch, [(0.8, 0.3), (0.0, 1.0)])
    assert events == []
    switch.muted = False
    events, t = stream(switch, [(0.0, 0.1), (0.8, 0.3), (0.0, DOUBLE_GAP + 0.05)], start=t)
    assert [e for _, e in events] == ["single"]
    later, _ = stream(switch, [(0.8, 0.3), (0.0, 0.1)], start=t)  # inside the refractory time
    assert later == [] and REFRACTORY > 0.3


def test_one_dropped_sample_does_not_split_a_clench_into_a_double():
    events, _ = stream(Switch(LEVELS), [(0.0, 0.2), (0.8, 0.2), (0.0, 0.01), (0.8, 0.2), (0.0, 1.0)])
    assert [e for _, e in events] == ["single"]


def test_a_slow_double_at_a_natural_pace_is_still_a_double():
    events, _ = stream(Switch(LEVELS), [(0.0, 0.2), (0.8, 0.3), (0.0, 0.35), (0.8, 0.3), (0.0, 1.0)])
    assert [e for _, e in events] == ["double"]


def test_a_waiting_single_is_dropped_when_the_link_drops():
    switch = Switch(LEVELS)
    events, t = stream(switch, [(0.0, 0.2), (0.8, 0.3), (0.0, 0.2)])
    later, _ = stream(switch, [(0.0, 1.0)], start=t + 120)  # the board comes back two minutes later
    assert events == [] and later == []


def test_a_waiting_single_is_dropped_when_arvex_starts_speaking():
    switch = Switch(LEVELS)
    events, t = stream(switch, [(0.0, 0.2), (0.8, 0.3), (0.0, 0.2)])
    switch.muted = True
    later, _ = stream(switch, [(0.0, 1.0)], start=t)
    assert events == [] and later == []


def test_a_clench_held_through_unmute_or_a_held_jaw_after_a_clench_is_not_a_gesture():
    switch = Switch(LEVELS)
    switch.muted = True
    _, t = stream(switch, [(0.0, 0.2), (0.8, 0.2)])
    switch.muted = False
    events, _ = stream(switch, [(0.8, 0.3), (0.0, 1.0)], start=t)  # the jaw was clenched before ARVEX stopped
    assert events == []
    events, _ = stream(Switch(LEVELS), [(0.0, 0.2), (0.8, 0.3), (0.0, 0.2), (0.8, 3.0), (0.0, 1.0)])
    assert events == []
