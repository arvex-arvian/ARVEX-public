"""What the echo canceller tells the barge-in guard: delay confidence and playback level (#927)."""

import numpy as np

from arvex.echo import EchoCanceller, ReferenceBuffer

from .test_echo import SR, N, room, run, voice


def test_delay_confidence_is_none_until_a_delay_is_found_then_set():
    canceller = EchoCanceller(ReferenceBuffer(), threaded=False)
    assert canceller.delay_confidence is None
    ref = voice(6, 1)
    _, canceller = run(ref, room(ref))
    assert canceller.delay_confidence is not None and canceller.delay_confidence >= 4.0


def test_delay_confidence_follows_a_repeat_find_of_the_same_delay():
    canceller = EchoCanceller(ReferenceBuffer(), threaded=False)
    canceller._use_delay((0.09, 30.0))
    assert canceller.delay_confidence == 30.0
    canceller._use_delay((0.09, 7.0))  # the same delay found again, weaker: the latest value counts
    assert canceller.delay_confidence == 7.0
    assert canceller.delay == 0.09


def test_playback_echo_is_none_before_ten_coupling_frames_and_while_nothing_plays():
    ref = voice(0.25, 1)  # 8 frames
    _, canceller = run(ref, room(ref))
    assert canceller.playback_echo() is None
    silent = np.zeros(int(2 * SR), dtype=np.float32)
    _, canceller = run(silent, silent)
    assert canceller.playback_echo() is None


def test_playback_echo_is_the_loudest_recent_reference_times_the_coupling():
    ref = voice(3, 1)
    mic = room(ref, gain=0.5)
    _, canceller = run(ref, mic)
    estimate = canceller.playback_echo()
    assert estimate is not None
    frames = ref[-int(0.5 * SR):][:len(ref[-int(0.5 * SR):]) // N * N].reshape(-1, N)
    loudest = float(np.sqrt(np.max(np.mean(frames.astype(np.float64) ** 2, axis=1))))
    # The room's tail adds to its direct path, so measure the coupling instead of assuming `gain`.
    coupling = float(np.sqrt(np.mean(mic.astype(np.float64) ** 2) / np.mean(ref.astype(np.float64) ** 2)))
    assert 0.5 * coupling * loudest < estimate < 1.5 * coupling * loudest


def test_delay_confidence_is_dropped_when_a_search_finds_nothing_while_sound_plays():
    ref = voice(3, 1)
    _, canceller = run(ref, room(ref))
    canceller._use_delay((canceller.delay, 40.0))
    assert canceller.delay_confidence == 40.0
    canceller._use_delay(None)
    assert canceller.delay_confidence is None
    assert canceller.delay > 0.0  # the delay itself stays in use


def test_delay_confidence_is_kept_when_a_search_finds_nothing_because_nothing_plays():
    canceller = EchoCanceller(ReferenceBuffer(), threaded=False)
    canceller._use_delay((0.09, 30.0))
    canceller._use_delay(None)
    assert canceller.delay_confidence == 30.0


def test_the_assistant_hands_the_echo_hints_to_the_barge_detector():
    from arvex.assistant import Assistant

    from .fakes import FakeBrain, FakeSynth, RecordingHub

    class Hints:
        delay_confidence = 12.0

        def playback_echo(self):
            return 0.05

    plain = Assistant(RecordingHub(), FakeBrain(), FakeSynth())
    assert plain._echo_hints() == (None, None)
    assistant = Assistant(RecordingHub(), FakeBrain(), FakeSynth(), echo=Hints())
    assert assistant._echo_hints() == (0.05, 12.0)
    seen = []
    assistant._barge.process = lambda frame, *hints: seen.append(hints) or False
    assistant._clip_playing = True
    assistant._feed_barge(np.zeros(N, dtype=np.float32))
    assert seen == [(0.05, 12.0)]
