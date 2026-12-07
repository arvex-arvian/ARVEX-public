"""Quick listening's pure parts (#1980): the stable-words rule on fake audio times, and the segmenter's read-only
hooks. The quiet-room pause and cap rules are unchanged: tests/test_audio.py still passes as it was."""

import numpy as np

from arvex.audio import SegmenterConfig, SpeechSegmenter
from arvex.audio_endpoint import MIN_PARTIAL_CONFIDENCE, STABLE_SECONDS, StableText, tail_words

from .quick_listening_fakes import noise_frame, quiet_frame, speech_frame

CONFIG = SegmenterConfig(calibration_seconds=0.0, max_seconds=3.0)


def test_the_last_three_words_are_compared_without_case_or_punctuation():
    assert tail_words("Remind me to call the Bank?") == ("call", "the", "bank")
    assert tail_words("I'm off.") == ("im", "off")
    assert tail_words("  ") == ()


def test_the_turn_ends_after_two_identical_partials_held_long_enough():
    rule = StableText()
    assert not rule.note("call the bank", 0.9, 1.0)
    assert not rule.note("call the bank.", 0.9, 1.0 + STABLE_SECONDS / 2)  # same words, not long enough yet
    assert rule.note("Call the bank?", 0.9, 1.0 + STABLE_SECONDS)


def test_new_words_start_the_hold_again():
    rule = StableText()
    rule.note("remind me to", 0.9, 1.0)
    assert not rule.note("remind me to call", 0.9, 1.4)
    assert not rule.note("remind me to call", 0.9, 1.0 + STABLE_SECONDS)  # held only 0.4 s since "call"
    assert rule.note("remind me to call", 0.9, 1.4 + STABLE_SECONDS)


def test_a_sliding_window_that_drops_words_off_the_front_still_matches():
    rule = StableText()
    rule.note("what is on my calendar tomorrow", 0.9, 3.0)
    assert rule.note("on my calendar tomorrow", 0.9, 3.0 + STABLE_SECONDS)


def test_empty_or_unsure_partials_never_end_the_turn_and_reset_the_hold():
    rule = StableText()
    for at in (1.0, 2.0, 3.0, 4.0):
        assert not rule.note("", 0.0, at)  # nothing, or only the vocabulary prompt (the decoder blanks it)
        assert not rule.note("Thank you.", MIN_PARTIAL_CONFIDENCE / 2, at + 0.5)  # Whisper on fan noise
    rule.note("call the bank", 0.9, 5.0)
    rule.note("", 0.0, 5.4)
    assert not rule.note("call the bank", 0.9, 5.0 + STABLE_SECONDS)  # the blank one started the count again


def test_reset_forgets_the_words():
    rule = StableText()
    rule.note("call the bank", 0.9, 1.0)
    rule.reset()
    assert not rule.note("call the bank", 0.9, 1.0 + STABLE_SECONDS)


def feed(segmenter, make, seconds):
    out = None
    for k in range(round(seconds / 0.03)):
        out = segmenter.process(make(k)) if out is None else out
    return out


def test_the_segmenter_tells_how_each_utterance_ended():
    seg = SpeechSegmenter(CONFIG)
    assert seg.last_end is None and seg.utterance == 0
    assert feed(seg, speech_frame, 0.6) is None and seg.utterance == 1 and seg.in_speech
    assert feed(seg, lambda k: quiet_frame(), 1.0) is not None and seg.last_end == "pause"
    seg.reset()
    assert seg.last_end == "pause"  # reset() keeps it for the turn's log line
    feed(seg, speech_frame, 0.2)
    assert seg.last_end is None and seg.utterance == 2  # cleared when the next speech starts
    assert feed(seg, lambda k: noise_frame(), 3.0) is not None and seg.last_end == "cap"


def test_end_now_hands_over_the_utterance_like_flush():
    seg = SpeechSegmenter(CONFIG)
    floor = seg.noise_floor
    feed(seg, speech_frame, 0.6)
    feed(seg, lambda k: noise_frame(), 0.6)
    assert seg.speech_seconds > 1.0 and seg.silent_seconds == 0.0
    audio = seg.end_now()
    assert audio is not None and audio.size >= int(1.2 * 16000) and seg.last_end == "stable"
    assert not seg.in_speech and seg.noise_floor == floor  # no relearning: only the cap path learns the floor


def test_end_now_respects_the_minimum_speech():
    seg = SpeechSegmenter(CONFIG)
    feed(seg, speech_frame, 0.12)  # in speech, but shorter than min_speech_seconds
    assert seg.in_speech and seg.end_now() is None and seg.last_end is None


def test_tail_is_the_last_seconds_of_the_utterance_and_the_clock_never_goes_back():
    seg = SpeechSegmenter(CONFIG)
    assert seg.tail(3.0) is None and seg.silent_seconds == 0.0
    feed(seg, speech_frame, 1.5)
    assert seg.tail(0.3).size == 10 * 480 and seg.tail(60.0).size == len(seg._frames) * 480
    feed(seg, lambda k: quiet_frame(), 0.15)
    assert seg.silent_seconds > 0.0
    clock = seg.audio_seconds
    seg.reset()
    assert seg.audio_seconds == clock and np.isclose(clock, 1.65)
