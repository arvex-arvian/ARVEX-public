import numpy as np

from arvex.audio import FRAME_SAMPLES, SegmenterConfig, SpeechSegmenter


def tone(seconds, amp=0.2):
    n = int(seconds * 16000)
    t = np.arange(n) / 16000
    return (amp * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def frames(signal):
    for start in range(0, len(signal) - FRAME_SAMPLES + 1, FRAME_SAMPLES):
        yield signal[start:start + FRAME_SAMPLES]


def run(segmenter, signal):
    return [seg for f in frames(signal) if (seg := segmenter.process(f)) is not None]


def test_detects_one_utterance_with_pre_roll():
    seg = SpeechSegmenter(SegmenterConfig(silence_seconds=0.5))
    signal = np.concatenate([np.zeros(16000, np.float32), tone(1.0), np.zeros(16000, np.float32)])
    out = run(seg, signal)
    assert len(out) == 1
    seconds = len(out[0]) / 16000
    assert 1.0 <= seconds <= 2.0  # speech + pre-roll + trailing silence


def test_ignores_silence_and_clicks():
    seg = SpeechSegmenter()
    click = np.zeros(16000, np.float32)
    click[8000:8100] = 0.5  # a few ms of noise is not speech
    assert run(seg, np.concatenate([np.zeros(16000, np.float32), click])) == []


def test_adapts_to_background_noise():
    rng = np.random.default_rng(0)
    seg = SpeechSegmenter()
    hum = (rng.standard_normal(16000 * 2) * 0.01).astype(np.float32)
    assert run(seg, hum) == []
    assert seg.noise_floor > 0.005
    speech = hum[:16000] + tone(1.0, amp=0.25)
    assert len(run(seg, np.concatenate([speech, hum]))) == 1


def test_cuts_overlong_utterances():
    seg = SpeechSegmenter(SegmenterConfig(max_seconds=2.0))
    syllables = tone(5.0) * (np.arange(5 * 16000) % 4800 < 3200)  # 0.2 s on, 0.1 s off, no long pause
    out = run(seg, np.concatenate([np.zeros(16000, np.float32), syllables.astype(np.float32)]))
    assert len(out) == 2
    assert seg.noise_floor < 0.01  # real speech that runs long is not learned as background
    assert all(len(o) / 16000 <= 2.1 for o in out)


def test_level_tracks_loudness():
    seg = SpeechSegmenter()
    seg.process(np.zeros(FRAME_SAMPLES, np.float32))
    assert seg.level == 0
    seg.process(tone(0.03, amp=0.3)[:FRAME_SAMPLES])
    assert seg.level > 0.5


def install_fake_sounddevice(monkeypatch, levels, default=0):
    """Fake mics: `levels` maps device number to (name, RMS level). Device 9 is an output-only speaker."""
    import sys
    import types

    devices = [{"name": name, "max_input_channels": 1, "hostapi": 0} for name, _ in levels.values()]
    devices.append({"name": "Speakers", "max_input_channels": 0, "hostapi": 0})
    devices.append({"name": "Microphone (WASAPI)", "max_input_channels": 1, "hostapi": 1})  # another sound system
    recorded = []

    def query_devices(device=None, kind=None):
        if device is None and kind is None:
            return devices
        return devices[default if device is None else device]

    def rec(frames, samplerate, channels, dtype, device):
        index = default if device is None else device
        if index >= len(levels):
            raise AssertionError("listened to a device on another sound system")
        recorded.append(index)
        return np.full((frames, channels), levels[index][1], np.float32)

    fake = types.SimpleNamespace(query_devices=query_devices, rec=rec, wait=lambda: None)
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    return recorded


def test_a_working_mic_is_not_silent(monkeypatch):
    from arvex.audio import check_mic

    recorded = install_fake_sounddevice(monkeypatch, {0: ("Headset", 0.01), 1: ("Microphone Array", 0.01)})
    check = check_mic(seconds=0.01)
    assert not check.silent and check.name == "Headset" and check.others == []
    assert recorded == [0]


def test_a_silent_mic_lists_the_mics_that_hear_sound(monkeypatch):
    from arvex.audio import check_mic, silent_mic_advice

    recorded = install_fake_sounddevice(monkeypatch, {0: ("Headset", 0.00001), 1: ("Microphone Array", 0.004),
                                                      2: ("Line In", 0.0)})
    check = check_mic(seconds=0.01)
    assert check.silent
    assert recorded == [0, 1, 2]  # not the speaker, not the same mic on another sound system
    assert check.others == [(1, "Microphone Array")]
    advice = silent_mic_advice(check, "Restart ARVEX.")
    assert '"Headset"' in advice and "ARVEX_MIC_DEVICE=1" in advice and "notepad .env" in advice
    assert advice.endswith("Restart ARVEX.")


def test_a_chosen_mic_number_is_measured(monkeypatch):
    from arvex.audio import check_mic

    recorded = install_fake_sounddevice(monkeypatch, {0: ("Headset", 0.0), 1: ("Microphone Array", 0.01)})
    check = check_mic("1", seconds=0.01)
    assert check.name == "Microphone Array" and not check.silent
    assert recorded == [1]


def test_advice_when_no_mic_hears_anything():
    from arvex.audio import MicCheck, silent_mic_advice

    advice = silent_mic_advice(MicCheck("Headset", 0.0, []), "Run the check again.")
    assert "No other microphone" in advice and "isn't muted" in advice


def hiss(seconds, rms=0.02, seed=1):
    rng = np.random.default_rng(seed)
    return (rng.standard_normal(int(seconds * 16000)) * rms).astype(np.float32)


def test_speech_in_a_hissy_room_ends_soon_after_the_speaker_stops():
    # Dilshan's mic: a steady hiss of about 0.02 RMS, above the starting guess for the floor.
    seg = SpeechSegmenter()
    room = hiss(1.0)
    speech = hiss(1.5, seed=2) + tone(1.5, amp=0.25)
    after = hiss(3.0, seed=3)
    out = run(seg, np.concatenate([room, speech]))
    assert out == [] and seg.in_speech
    ended_at = None
    for i, frame in enumerate(frames(after)):
        if seg.process(frame) is not None:
            ended_at = (i + 1) * FRAME_SAMPLES / 16000
            break
    assert ended_at is not None and ended_at <= 1.0  # not the 15 s timeout
    assert 0.015 < seg.noise_floor < 0.025


def test_hiss_alone_is_never_speech():
    seg = SpeechSegmenter()
    assert run(seg, hiss(5.0)) == []
    assert not seg.in_speech


def test_no_speech_starts_while_learning_the_room():
    seg = SpeechSegmenter()
    assert run(seg, tone(0.5)) == []
    assert not seg.in_speech


def test_segmenters_can_share_what_they_learned():
    from arvex.audio import NoiseFloor

    noise = NoiseFloor()
    wake, listen = SpeechSegmenter(noise=noise), SpeechSegmenter(noise=noise)
    run(wake, hiss(1.0))
    assert listen.noise.calibrated and listen.noise_floor > 0.015
    out = run(listen, np.concatenate([tone(1.0, amp=0.25) + hiss(1.0, seed=4), hiss(1.0, seed=5)]))
    assert len(out) == 1


def test_a_room_that_gets_louder_is_learned_after_one_long_cut():
    seg = SpeechSegmenter(SegmenterConfig(max_seconds=2.0))
    run(seg, np.zeros(16000, np.float32))  # a silent room is learned first
    out = run(seg, hiss(3.0, rms=0.03))  # then a fan comes on
    assert len(out) == 1 and not seg.in_speech  # one cut at max_seconds, then the fan is background
    assert seg.noise_floor > 0.02
    assert run(seg, hiss(5.0, rms=0.03, seed=6)) == []


def test_speech_during_calibration_is_forgotten_once_the_room_is_heard():
    seg = SpeechSegmenter()
    run(seg, np.concatenate([tone(0.5, amp=0.25), hiss(3.0, rms=0.005)]))  # talked over the first second
    assert seg.noise_floor < 0.01
    assert len(run(seg, np.concatenate([tone(1.0, amp=0.25), np.zeros(16000, np.float32)]))) == 1


def spiky_hiss(seconds, rms=0.016, spike=0.045, every=10, seed=7):
    """Hiss whose median is well under the threshold, but with a loud frame every `every` frames."""
    out = hiss(seconds, rms=rms, seed=seed)
    for i, start in enumerate(range(0, len(out) - FRAME_SAMPLES + 1, FRAME_SAMPLES)):
        if i % every == 0:
            out[start:start + FRAME_SAMPLES] *= spike / rms
    return out


def frames_until_end(seg, signal):
    for i, frame in enumerate(frames(signal)):
        if seg.process(frame) is not None:
            return (i + 1) * FRAME_SAMPLES / 16000
    return None


def test_hiss_spikes_dont_keep_an_utterance_going():
    seg = SpeechSegmenter()
    run(seg, hiss(1.0, rms=0.016))
    run(seg, spiky_hiss(0.5, seed=8) + tone(0.5, amp=0.25))
    assert seg.in_speech
    ended = frames_until_end(seg, spiky_hiss(5.0, seed=9))
    assert ended is not None and ended <= 1.2  # not the 15 s cap


def test_follow_up_through_a_shared_floor_ends_in_spiky_hiss():
    from arvex.audio import NoiseFloor

    noise = NoiseFloor()
    wake, listen = SpeechSegmenter(noise=noise), SpeechSegmenter(noise=noise)
    run(wake, spiky_hiss(2.0))
    assert len(run(wake, np.concatenate([tone(0.8, amp=0.25) + hiss(0.8, rms=0.016), spiky_hiss(1.5, seed=10)]))) == 1
    run(listen, spiky_hiss(0.5, seed=11) + tone(0.5, amp=0.25))
    ended = frames_until_end(listen, spiky_hiss(5.0, seed=12))
    assert ended is not None and ended <= 1.2


def test_a_ducked_mic_after_arvex_speaks_doesnt_sink_the_floor():
    # Dilshan's mic array sends near-zero frames for about 2 s after unmute (Windows echo cancelling).
    from arvex.audio import NoiseFloor

    noise = NoiseFloor()
    wake, listen = SpeechSegmenter(noise=noise), SpeechSegmenter(noise=noise)
    run(wake, hiss(2.0, rms=0.016))
    floor = noise.value
    run(listen, np.zeros(32000, np.float32) + 0.0001)  # the ducked mic
    assert noise.value > 0.5 * floor
    run(listen, hiss(0.5, rms=0.016, seed=13) + tone(0.5, amp=0.25))
    ended = frames_until_end(listen, hiss(5.0, rms=0.016, seed=14))
    assert ended is not None and ended <= 1.2  # not the 15 s cap


def test_a_room_that_really_goes_quiet_lowers_the_floor():
    seg = SpeechSegmenter()
    run(seg, hiss(2.0, rms=0.016))
    run(seg, hiss(3.0, rms=0.002, seed=15))  # the fan was switched off
    assert seg.noise_floor < 0.004


def test_a_mic_that_stays_dead_is_learned_after_a_while():
    seg = SpeechSegmenter()
    run(seg, hiss(2.0, rms=0.016))
    run(seg, np.full(16000 * 8, 0.0001, np.float32))
    assert seg.noise_floor < 0.001


def test_a_quiet_real_room_is_not_mistaken_for_a_dead_mic():
    seg = SpeechSegmenter()
    run(seg, hiss(2.0, rms=0.003))
    run(seg, hiss(2.0, rms=0.0025, seed=16))
    assert 0.002 < seg.noise_floor < 0.0035
