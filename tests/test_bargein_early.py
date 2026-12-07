"""Barge-in must not fire on ARVEX's own echo in the first 1.2 s of a clip (#927)."""

import numpy as np
import pytest

from arvex.assistant import ECHO_BARGE_CONFIG
from arvex.audio import BargeInConfig, BargeInDetector, NoiseFloor


def flat(level):
    return np.full(480, level, dtype=np.float32)  # rms is exactly the level


def echo_detector(echo=0.0146):
    """A detector like the field's: the learned echo is as low as the log of 28 Oct says."""
    detector = BargeInDetector(NoiseFloor(), ECHO_BARGE_CONFIG)
    detector.noise.value = 0.005
    for _ in range(330):
        detector._learn_echo(echo)
    detector.reset()
    return detector


def play(detector, frames, playback=0.0146, confidence=7.0):
    return [detector.process(frame, playback, confidence) for frame in frames]


def test_own_echo_at_half_a_second_does_not_cut_arvex_off_but_the_same_level_later_does():
    """28 Oct 13:39: mic 0.0949 against echo 0.0146, 0.46 s and 0.57 s into the voice."""
    detector = echo_detector()
    assert not any(play(detector, [flat(0.0146)] * 8 + [flat(0.0949)] * 11))  # up to 0.57 s
    detector = echo_detector()
    results = play(detector, [flat(0.0146)] * 40 + [flat(0.0949)] * 10)  # 1.2 s of voice, then the same level
    assert not any(results[:40])
    assert True in results[40:]


def test_a_loud_interruption_inside_the_first_second_still_cuts_in():
    detector = echo_detector()
    results = play(detector, [flat(0.0146)] * 16 + [flat(0.3)] * 10)  # 0.5 s in, over 8x the echo
    assert True in results[16:]


def test_early_threshold_uses_the_playback_level_when_the_learned_echo_is_lower():
    detector = echo_detector(echo=0.005)
    detector.process(flat(0.005), 0.05, 20.0)
    assert detector.threshold() == pytest.approx(0.05 * 8.0)  # not the learned echo's 0.005 * 8
    for _ in range(40):
        detector.process(flat(0.005), 0.05, 20.0)
    assert detector.threshold() < 0.05 * 8.0  # after 1.2 s the ordinary threshold again


def test_a_weak_echo_delay_raises_the_threshold_and_says_why(caplog):
    detector = echo_detector()
    for _ in range(40):
        detector.process(flat(0.0146), None, 20.0)
    sure = detector.threshold()
    with caplog.at_level("INFO", logger="arvex.audio"):
        detector.process(flat(0.0146), None, 7.0)
        detector.process(flat(0.0146), None, 7.0)
    assert detector.threshold() == pytest.approx(sure * 1.5)
    assert [r.getMessage() for r in caplog.records if "unsure" in r.getMessage()] == [
        "Barge-in: echo delay unsure (confidence 7.0 < 10), echo ratio 2.0 -> 3.0"]


def test_barge_in_log_line_gives_time_into_the_clip_and_delay_confidence(caplog):
    detector = echo_detector()
    with caplog.at_level("INFO", logger="arvex.audio"):
        play(detector, [flat(0.0146)] * 16 + [flat(0.3)] * 10)
    line = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("Barge-in: mic level"))
    assert "s into the clip, delay confidence 7.0, playback echo 0.0146" in line


def test_the_guard_never_lowers_the_threshold():
    rng = np.random.default_rng(1)
    for _ in range(50):
        plain = BargeInDetector(NoiseFloor(), BargeInConfig(ignore_seconds=0.25, pre_roll_seconds=0.5))
        guarded = BargeInDetector(NoiseFloor(), ECHO_BARGE_CONFIG)
        noise = rng.uniform(0.0, 0.05)
        for detector in (plain, guarded):
            detector.noise.value = noise
        for _ in range(int(rng.integers(0, 60))):
            level = rng.uniform(0.0, 0.1)
            for detector in (plain, guarded):
                detector._learn_echo(level)
                detector._clip_frames += 1
        guarded._playback_echo = float(rng.uniform(0.0, 0.1)) if rng.random() < 0.7 else None
        guarded._delay_confidence = float(rng.uniform(0.0, 30.0)) if rng.random() < 0.7 else None
        assert guarded.threshold() >= plain.threshold()


def test_without_hints_or_early_config_the_detector_is_unchanged():
    rng = np.random.default_rng(3)
    frames = [rng.standard_normal(480).astype(np.float32) * level for level in [0.01] * 30 + [0.3] * 30]
    old, new = BargeInDetector(NoiseFloor()), BargeInDetector(NoiseFloor())
    assert [old.process(f) for f in frames] == [new.process(f, None, None) for f in frames]
    assert new.threshold() == old.threshold()
