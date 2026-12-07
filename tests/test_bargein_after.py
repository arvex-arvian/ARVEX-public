"""What happens to the clip after a barge-in: one log line per outcome, and the face never looks frozen (#920)."""

import numpy as np

from arvex.assistant import Assistant
from arvex.audio import BargeInConfig, BargeInDetector, NoiseFloor

from .fakes import FakeBrain, FakeMic, FakeSynth, FakeTranscriber, RecordingHub
from .test_assistant import FAST_VAD, running, wait_for  # noqa: F401  (running is a fixture)
from .test_bargein import STORY


def after_barge_in(caplog):
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith("After barge-in:")]


async def cut_in(running, stt_results, caplog):  # noqa: F811
    """A reply being spoken, with the mic open for a cut-in. The listen after a cut-in times out in 0.4 s."""
    caplog.set_level("INFO")
    hub, mic = RecordingHub(), FakeMic()
    hub.hold = True
    assistant = running(Assistant(hub, FakeBrain(STORY), FakeSynth(), FakeTranscriber(stt_results), mic,
                                  segmenter_config=FAST_VAD, follow_up_seconds=0, listen_timeout=0.4))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: hub.state == "speaking")
    await wait_for(lambda: assistant._mode == "barge")
    mic.silence(0.7)  # past the start of the clip, which is never a barge-in
    return hub, mic, assistant


async def test_a_cut_in_followed_by_silence_is_logged_and_the_face_goes_idle(caplog, running):  # noqa: F811
    hub, mic, assistant = await cut_in(running, ["Tell me a story"], caplog)

    async def nothing(future):  # the listen ends at its deadline with no clip
        return None

    assistant._await_speech = nothing
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: after_barge_in(caplog), timeout=5.0)
    assert after_barge_in(caplog) == ["After barge-in: no speech before timeout"]
    await wait_for(lambda: hub.states()[-1] == "idle")


async def test_a_cut_in_that_transcribes_to_filler_is_logged_and_the_face_goes_idle(caplog, running):  # noqa: F811
    hub, mic, assistant = await cut_in(running, ["Tell me a story", "you"], caplog)
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: after_barge_in(caplog))
    assert after_barge_in(caplog) == ["After barge-in: filler/empty transcript"]
    await wait_for(lambda: hub.states()[-1] == "idle")


async def test_a_cut_in_judged_to_be_arvex_own_voice_is_logged_and_the_face_goes_idle(caplog, running):  # noqa: F811
    hub, mic, assistant = await cut_in(running, ["Tell me a story", "Once upon a time"], caplog)

    class Echo:
        async def verdict(self, text):
            return "same words"

        def cancel(self):
            pass

    assistant.own_voice.begin = lambda *args, **kwargs: Echo()
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: after_barge_in(caplog), timeout=5.0)
    assert after_barge_in(caplog) == ["After barge-in: own voice ignored"]
    await wait_for(lambda: hub.states()[-1] == "idle")


async def test_a_cut_in_followed_by_a_sentence_is_still_the_next_turn(caplog, running):  # noqa: F811
    hub, mic, assistant = await cut_in(running, ["Tell me a story", "What time is it?"], caplog)
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: after_barge_in(caplog))
    assert after_barge_in(caplog) == ["After barge-in: turn"]
    assert "What time is it?" not in caplog.text  # the words are never logged at info


async def test_saying_stop_after_a_cut_in_is_logged_as_stopped(caplog, running):  # noqa: F811
    hub, mic, assistant = await cut_in(running, ["Tell me a story", "Stop."], caplog)
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: after_barge_in(caplog))
    assert after_barge_in(caplog) == ["After barge-in: stopped"]


def cut_in_line(caplog, echo, mic):
    caplog.clear()
    caplog.set_level("INFO")
    detector = BargeInDetector(NoiseFloor(), BargeInConfig(min_rms=0.0))
    for _ in range(300):
        detector._learn_echo(echo)
    detector.reset()
    detector._ignore = 0
    assert any([detector.process(np.full(480, mic, dtype=np.float32)) for _ in range(40)])
    return next(r.getMessage() for r in caplog.records if r.getMessage().startswith("Barge-in: mic level"))


def test_a_cut_in_under_three_times_the_echo_is_tagged_possible_echo(caplog):
    assert cut_in_line(caplog, 0.046, 0.12).endswith(", possible echo")  # the 28 Oct case: still allowed, now tagged


def test_a_clear_cut_in_is_not_tagged(caplog):
    assert "possible echo" not in cut_in_line(caplog, 0.01, 0.5)
