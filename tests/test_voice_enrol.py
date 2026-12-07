"""Guided voice enrolment (#255): clip checks, scoring, the screen's session and the dropped-WAV route.

No microphone, speakers, API key or speaker model: a fake assistant hands out scripted clips, a fake verifier
stands in for ECAPA.
"""

import asyncio
import io
import wave

import numpy as np
import pytest
from aiohttp.test_utils import TestClient, TestServer

from arvex import voiceid
from arvex.assistant import Assistant, Capture
from arvex.hub import UIHub
from arvex.server import MAX_ENROL_UPLOAD, create_app
from arvex.skills import SkillContext, discover, find_skill
from arvex.skills import voice_enrol as ve
from arvex.skills.voice_enrol import EnrolSession, VoiceEnrolSkill, spoken_action
from arvex.voiceid import QualityConfig, VoiceIdError, check_clip, strength

from .fakes import FakeBrain, FakeMic, FakeSynth, FakeTranscriber, RecordingHub
from .test_assistant import wait_for

CFG = QualityConfig()
QUIET_ROOM = 0.004


def speech(seconds=2.0, amplitude=0.3, lead=0.2):
    t = np.arange(int(seconds * 16000)) / 16000
    tone = (amplitude * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    return np.concatenate([np.zeros(int(lead * 16000), dtype=np.float32), tone,
                           np.zeros(int(lead * 16000), dtype=np.float32)])


def wav_bytes(audio, rate=16000):
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
    return out.getvalue()


# --- the four clip checks ---

def test_a_clear_clip_is_great():
    assert check_clip(speech(), QUIET_ROOM, CFG) == "great"


def test_speech_under_the_level_is_too_quiet():
    assert check_clip(speech(amplitude=0.02), QUIET_ROOM, CFG) == "too_quiet"


def test_a_silent_clip_is_too_quiet():
    assert check_clip(np.zeros(32000, dtype=np.float32), QUIET_ROOM, CFG) == "too_quiet"


def test_noise_close_to_the_speech_is_too_noisy():
    assert check_clip(speech(amplitude=0.2), 0.03, CFG) == "too_noisy"


def test_under_the_minimum_seconds_is_too_short():
    assert check_clip(speech(seconds=1.0), QUIET_ROOM, CFG) == "too_short"


def test_the_minimum_seconds_can_be_asked_for():
    assert check_clip(speech(seconds=2.0), QUIET_ROOM, CFG, min_seconds=3.0) == "too_short"
    assert check_clip(speech(seconds=3.5), QUIET_ROOM, CFG, min_seconds=3.0) == "great"


def test_the_first_failing_check_wins():
    quiet_and_short = speech(seconds=0.5, amplitude=0.02)
    assert check_clip(quiet_and_short, QUIET_ROOM, CFG) == "too_quiet"


def test_thresholds_come_from_the_config():
    loose = QualityConfig(min_speech_rms=0.5)
    assert check_clip(speech(), QUIET_ROOM, loose) == "too_quiet"
    assert check_clip(speech(amplitude=0.2), 0.03, QualityConfig(min_snr_db=5.0)) == "great"


@pytest.mark.parametrize("score,word", [(0.9, "strong"), (0.55, "strong"), (0.5499, "ok"), (0.40, "ok"),
                                         (0.3999, "weak"), (-0.2, "weak")])
def test_scores_map_to_strong_ok_weak(score, word):
    assert strength(score, CFG) == word


def test_the_cut_offs_come_from_the_config():
    assert strength(0.7, QualityConfig(strong=0.8, ok=0.6)) == "ok"


# --- the audio helpers ---

def test_a_wav_is_read_from_memory_and_cut_to_the_limit():
    audio = voiceid.audio_from_wav(io.BytesIO(wav_bytes(speech(seconds=5.0))), max_seconds=2.0)
    assert len(audio) == 2 * 16000


def test_a_non_wav_gets_a_plain_error():
    with pytest.raises(VoiceIdError, match="WAV"):
        voiceid.audio_from_wav(io.BytesIO(b"ID3 this is an mp3"))


class FakeVerifier:
    """Warm-ups (silence) and the enrolment get `enrol`; every later call (the test clip) gets the next of `tests`."""

    def __init__(self, tests=((1.0, 0.0),)):
        self.enrol = (1.0, 0.0)
        self.tests = list(tests)

    def embed(self, audio, sr=16000):
        vec = np.zeros(192, dtype=np.float32)
        if audio.any() and len(audio) < 40000:  # a single clip, not the joined enrolment
            vec[:2] = self.tests.pop(0) if len(self.tests) > 1 else self.tests[0]
        else:
            vec[:2] = self.enrol
        return vec


def test_score_is_the_cosine_against_the_saved_voiceprint(tmp_path):
    voiceid.enrol_audio(speech(seconds=4.0), tmp_path, FakeVerifier())
    same = voiceid.score_voice(speech(), tmp_path, FakeVerifier(tests=[(1.0, 0.0)]))
    assert same == pytest.approx(1.0)
    other = FakeVerifier(tests=[(0.0, 1.0)])
    assert voiceid.score_voice(speech(), tmp_path, other) == pytest.approx(0.0)


def test_scoring_without_a_voiceprint_says_so(tmp_path):
    with pytest.raises(VoiceIdError, match="no voiceprint"):
        voiceid.score_voice(speech(), tmp_path, FakeVerifier())


# --- the session ---

class FakeHub:
    def __init__(self):
        self.sent = []
        self.enrol = None
        self.enrol_upload = None
        self.states = []
        self.handlers = []
        self.has_clients = True

    async def broadcast(self, message):
        self.sent.append(message)

    async def set_state(self, state, detail=""):
        self.states.append(state)

    def on_message(self, handler):
        self.handlers.append(handler)

    def phases(self):
        return [m["phase"] for m in self.sent if m["type"] == "enrol"]


class FakeOwnVoice:
    def __init__(self, verifier, voice_dir):
        self.verifier, self.voice_dir = verifier, voice_dir


class FakeAssistant:
    """capture() hands out scripted clips; None means nobody spoke."""

    def __init__(self, own_voice, clips=(), listening=False, transcripts=()):
        self.own_voice = own_voice
        self.clips = list(clips)
        self.can_listen = listening
        self.transcriber = FakeTranscriber(transcripts)
        self.captures = 0

    async def capture(self, timeout):
        self.captures += 1
        if self.clips:
            return self.clips.pop(0)
        await asyncio.sleep(timeout if timeout < 1 else 30)  # a quiet room until cancelled
        return None


def great():
    return Capture(speech(), QUIET_ROOM)


def office(tmp_path, clips, verifier=None, **kwargs):
    hub = FakeHub()
    assistant = FakeAssistant(FakeOwnVoice(verifier or FakeVerifier(), tmp_path / "voice"), clips, **kwargs)
    skill = VoiceEnrolSkill()
    ctx = SkillContext(hub=hub, assistant=assistant)
    assert skill.setup(ctx)
    return skill, ctx, hub, assistant


def click(skill, action):
    skill._on_message({"type": "enrol", "action": action})


async def press(skill, hub, action):
    """Press a button the way a person does: once the screen is waiting for it, and then once the screen moves on."""
    def screen() -> list:
        return [m for m in hub.sent if m.get("type") == "enrol"]
    await wait_for(lambda: screen() and screen()[-1].get("phase") in ("step", "test", "verdict"))
    before = len(screen())
    click(skill, action)
    await wait_for(lambda: len(screen()) > before)


async def start(skill, ctx, wait=True):
    task = asyncio.create_task(skill.run(ctx, "open"))
    if wait:
        await wait_for(lambda: skill.active is not None and ctx.hub.enrol is not None)  # the first screen is up
    return task


def saved(tmp_path):
    return (tmp_path / "voice" / "dilshan" / "embedding.npy").exists()


async def test_six_good_clips_are_saved_and_tested(tmp_path):
    skill, ctx, hub, assistant = office(tmp_path, [great() for _ in range(7)])
    task = await start(skill, ctx)
    for _ in range(7):  # six lines, then "Hello ARVEX"
        await press(skill, hub, "record")
    line = await asyncio.wait_for(task, 5)

    assert line == ve.SAID_STRONG
    steps = [m for m in hub.sent if m.get("phase") == "step"]
    assert [(m["n"], m["total"]) for m in steps] == [(n, 6) for n in range(1, 7)]
    assert [m["sentence"] for m in steps] == list(ve.SENTENCES)
    assert [m["result"] for m in hub.sent if m.get("phase") == "result"] == ["great"] * 6
    phases = hub.phases()
    assert phases.index("saving") < phases.index("test") < phases.index("verdict")
    assert [m["verdict"] for m in hub.sent if m.get("phase") == "verdict"] == ["strong"]
    assert phases[-1] == "done" and "closed" not in phases
    assert saved(tmp_path) and hub.enrol is None and skill.active is None and hub.enrol_upload is None


async def test_nothing_is_recorded_before_record_is_pressed(tmp_path):
    skill, ctx, hub, assistant = office(tmp_path, [great()])
    task = await start(skill, ctx)
    await asyncio.sleep(0.2)
    assert assistant.captures == 0 and not hub.states[1:]
    click(skill, "cancel")
    await asyncio.wait_for(task, 5)
    assert assistant.captures == 0


async def test_a_failed_clip_is_redone_and_not_kept(tmp_path):
    quiet = Capture(speech(amplitude=0.02), QUIET_ROOM)
    skill, ctx, hub, _ = office(tmp_path, [quiet, great()])
    task = await start(skill, ctx)
    click(skill, "record")
    await wait_for(lambda: any(m.get("result") == "too_quiet" for m in hub.sent))
    click(skill, "redo")
    await wait_for(lambda: any(m.get("result") == "great" for m in hub.sent))
    steps = [m["n"] for m in hub.sent if m.get("phase") == "step"]
    assert steps == [1, 2]  # the redo stayed on line 1, then line 2 came
    click(skill, "cancel")
    await asyncio.wait_for(task, 5)
    assert not saved(tmp_path)


async def test_a_double_click_on_record_does_not_start_the_next_line(tmp_path):
    skill, ctx, hub, assistant = office(tmp_path, [great(), great()])
    task = await start(skill, ctx)
    click(skill, "record")
    click(skill, "record")  # the second click lands while the first clip is recording
    await wait_for(lambda: [m["n"] for m in hub.sent if m.get("phase") == "step"] == [1, 2])
    await asyncio.sleep(0.2)
    assert assistant.captures == 1  # line 2 waits for its own click
    click(skill, "cancel")
    await asyncio.wait_for(task, 5)


async def test_a_cancel_pressed_while_recording_still_closes_the_screen(tmp_path):
    skill, ctx, hub, assistant = office(tmp_path, [great()])
    task = await start(skill, ctx)
    click(skill, "record")
    click(skill, "cancel")  # pressed during the clip: not thrown away
    assert await asyncio.wait_for(task, 5) == ve.SAID_NOTHING_SAVED
    assert assistant.captures == 1 and not saved(tmp_path)


async def test_three_misses_on_one_line_add_advice(tmp_path):
    noisy = Capture(speech(amplitude=0.2), 0.03)
    skill, ctx, hub, _ = office(tmp_path, [noisy, noisy, noisy])
    task = await start(skill, ctx)
    for _ in range(3):
        click(skill, "record")
        await asyncio.sleep(0.05)
    await wait_for(lambda: len([m for m in hub.sent if m.get("phase") == "result"]) == 3)
    results = [m for m in hub.sent if m.get("phase") == "result"]
    assert [m["result"] for m in results] == ["too_noisy"] * 3
    assert [bool(m.get("advice")) for m in results] == [False, False, True]
    click(skill, "cancel")
    await asyncio.wait_for(task, 5)


async def test_nobody_speaking_counts_as_too_quiet(tmp_path):
    skill, ctx, hub, assistant = office(tmp_path, [None])
    task = await start(skill, ctx)
    click(skill, "record")
    await wait_for(lambda: any(m.get("result") for m in hub.sent))
    assert [m["result"] for m in hub.sent if m.get("phase") == "result"] == ["too_quiet"]
    click(skill, "cancel")
    await asyncio.wait_for(task, 5)


async def test_cancel_saves_nothing(tmp_path):
    skill, ctx, hub, _ = office(tmp_path, [great(), great()])
    task = await start(skill, ctx)
    for _ in range(2):
        click(skill, "record")
        await asyncio.sleep(0.05)
    await wait_for(lambda: len([m for m in hub.sent if m.get("phase") == "result"]) == 2)
    click(skill, "cancel")
    line = await asyncio.wait_for(task, 5)
    assert line == ve.SAID_NOTHING_SAVED
    assert not (tmp_path / "voice").exists()
    assert hub.phases()[-1] == "closed" and hub.enrol is None and skill.active is None


async def test_cancel_keeps_the_old_voiceprint(tmp_path):
    voiceid.enrol_audio(speech(seconds=4.0), tmp_path / "voice", FakeVerifier())
    before = (tmp_path / "voice" / "dilshan" / "embedding.npy").read_bytes()
    skill, ctx, hub, _ = office(tmp_path, [great() for _ in range(5)], verifier=FakeVerifier())
    task = await start(skill, ctx)
    for _ in range(5):
        click(skill, "record")
        await asyncio.sleep(0.05)
    click(skill, "cancel")
    await asyncio.wait_for(task, 5)
    assert (tmp_path / "voice" / "dilshan" / "embedding.npy").read_bytes() == before


async def test_idle_for_too_long_closes_and_saves_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(ve, "IDLE_SECONDS", 0.2)
    skill, ctx, hub, _ = office(tmp_path, [])
    line = await asyncio.wait_for(skill.run(ctx, "open"), 5)
    assert line == ve.SAID_NOTHING_SAVED and hub.phases()[-1] == "closed" and not saved(tmp_path)


async def test_the_last_face_leaving_closes_it(tmp_path):
    skill, ctx, hub, _ = office(tmp_path, [])
    task = await start(skill, ctx)
    hub.has_clients = False
    assert await asyncio.wait_for(task, 5) == ve.SAID_NOTHING_SAVED
    assert hub.phases()[-1] == "closed"


async def test_the_kill_switch_cancelling_the_turn_closes_the_screen(tmp_path):
    skill, ctx, hub, _ = office(tmp_path, [great()])
    task = await start(skill, ctx)
    click(skill, "record")
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert hub.phases()[-1] == "closed" and skill.active is None and hub.enrol is None and not saved(tmp_path)


async def test_a_weak_voice_offers_three_more_lines_and_tests_again(tmp_path):
    verifier = FakeVerifier(tests=[(0.0, 1.0), (1.0, 0.0)])
    skill, ctx, hub, _ = office(tmp_path, [great() for _ in range(11)], verifier=verifier)
    task = await start(skill, ctx)
    for _ in range(7):
        await press(skill, hub, "record")
    await wait_for(lambda: any(m.get("verdict") == "weak" for m in hub.sent))
    weak = [m for m in hub.sent if m.get("verdict") == "weak"][0]
    assert not weak.get("final")
    for i in range(5):  # "Record 3 more", three lines, then "Hello ARVEX" again
        await press(skill, hub, "more" if i == 0 else "record")
    line = await asyncio.wait_for(task, 5)
    steps = [(m["n"], m["total"]) for m in hub.sent if m.get("phase") == "step"]
    assert steps[-3:] == [(7, 9), (8, 9), (9, 9)]
    assert [m["verdict"] for m in hub.sent if m.get("phase") == "verdict"] == ["weak", "strong"]
    assert line == ve.SAID_STRONG
    with wave.open(str(tmp_path / "voice" / "dilshan" / "enrolment.wav")) as w:
        assert w.getnframes() / 16000 > 9 * 1.5  # all nine clips went into the voiceprint


async def test_weak_twice_is_final_and_ends_with_advice(tmp_path):
    verifier = FakeVerifier(tests=[(0.0, 1.0)])
    skill, ctx, hub, _ = office(tmp_path, [great() for _ in range(11)], verifier=verifier)
    task = await start(skill, ctx)
    for _ in range(7):
        await press(skill, hub, "record")
    await wait_for(lambda: any(m.get("verdict") == "weak" for m in hub.sent))
    for i in range(5):
        await press(skill, hub, "more" if i == 0 else "record")
    line = await asyncio.wait_for(task, 5)
    verdicts = [m for m in hub.sent if m.get("phase") == "verdict"]
    assert [bool(m.get("final")) for m in verdicts] == [False, True]
    assert line == ve.SAID_WEAK


async def test_a_short_hello_is_asked_for_again(tmp_path):
    short = Capture(speech(seconds=0.3), QUIET_ROOM)
    skill, ctx, hub, _ = office(tmp_path, [great() for _ in range(6)] + [short, great()])
    task = await start(skill, ctx)
    for _ in range(8):
        await press(skill, hub, "record")
    assert await asyncio.wait_for(task, 5) == ve.SAID_STRONG
    assert any(m.get("phase") == "test" and m.get("retry") for m in hub.sent)


async def test_a_voice_id_error_is_shown_plainly_and_nothing_is_saved(tmp_path):
    class Broken(FakeVerifier):
        def embed(self, audio, sr=16000):
            if audio.any():
                raise RuntimeError("model blew up")
            return super().embed(audio, sr)

    skill, ctx, hub, _ = office(tmp_path, [great() for _ in range(6)], verifier=Broken())
    task = await start(skill, ctx)
    for _ in range(6):
        await press(skill, hub, "record")
    await wait_for(lambda: "error" in hub.phases())
    assert [m["message"] for m in hub.sent if m.get("phase") == "error"] == [
        "I couldn't compute the voiceprint. Nothing was saved."]
    click(skill, "cancel")
    await asyncio.wait_for(task, 5)
    assert not saved(tmp_path) and hub.phases()[-1] == "closed"


async def test_without_the_voice_packages_arvex_says_so_with_no_popup(tmp_path):
    skill, ctx, hub, assistant = office(tmp_path, [])
    assistant.own_voice = FakeOwnVoice(None, None)
    task = await start(skill, ctx, wait=False)
    assert await asyncio.wait_for(task, 5) == ve.SAID_UNAVAILABLE
    assert hub.phases() == ["closed"] and assistant.captures == 0 and skill.active is None


async def test_the_face_only_gets_words_and_numbers_never_audio_or_scores(tmp_path):
    skill, ctx, hub, _ = office(tmp_path, [great() for _ in range(7)])
    task = await start(skill, ctx)
    for _ in range(7):
        await press(skill, hub, "record")
    await asyncio.wait_for(task, 5)
    allowed = {"type", "phase", "n", "total", "sentence", "result", "verdict", "advice", "final", "retry",
               "message", "upload"}
    for message in hub.sent:
        assert set(message) <= allowed, message
        assert all(isinstance(v, (str, int, bool)) for v in message.values()), message


async def test_a_dropped_wav_runs_the_same_checks_and_enrolment(tmp_path):
    skill, ctx, hub, _ = office(tmp_path, [great()])
    task = await start(skill, ctx)
    assert await hub.enrol_upload(speech(seconds=1.0)) is True  # too short for a whole recording
    await wait_for(lambda: any(m.get("upload") for m in hub.sent))
    assert [m["result"] for m in hub.sent if m.get("upload")] == ["too_short"]
    assert not saved(tmp_path)
    assert await hub.enrol_upload(speech(seconds=4.0, lead=0.5)) is True  # a file has no separate room reading
    await wait_for(lambda: "test" in hub.phases())
    assert saved(tmp_path)
    click(skill, "record")
    assert await asyncio.wait_for(task, 5) == ve.SAID_STRONG


async def test_an_upload_is_refused_once_the_clips_are_being_saved(tmp_path):
    session = EnrolSession(FakeHub(), FakeAssistant(None), FakeVerifier(), tmp_path, CFG)
    assert await session.accept_upload(speech()) is False


# --- spoken commands ---

@pytest.mark.parametrize("text,action", [
    ("Ready.", "record"), ("Arvex, ready", "record"), ("redo", "record"), ("Again!", "record"),
    ("more", "more"), ("Record more", "more"), ("Cancel", "cancel"), ("Close that.", "cancel"),
    ("what's the weather", None), ("I am ready to go home now", None), ("", None),
])
def test_spoken_commands(text, action):
    assert spoken_action(text) == action


@pytest.mark.parametrize("text", ["learn my voice", "Arvex, learn my voice.", "enrol my voice", "Enroll my voice"])
def test_the_open_command(text):
    assert VoiceEnrolSkill().match(text) == "open"


@pytest.mark.parametrize("text", ["learn my voice please tell me how", "what is my voice", "remember my voice",
                                  "do you like my voice"])
def test_other_requests_are_not_taken(text):
    assert VoiceEnrolSkill().match(text) is None


def test_the_skill_is_found_and_can_be_switched_off(monkeypatch):
    assert VoiceEnrolSkill in discover()
    monkeypatch.setenv("ARVEX_VOICE_ENROL", "false")
    assert VoiceEnrolSkill().setup(SkillContext(hub=FakeHub())) is False
    assert find_skill([VoiceEnrolSkill()], "learn my voice") is not None


def test_thresholds_are_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("ARVEX_ENROL_MIN_SPEECH_RMS", "0.05")
    monkeypatch.setenv("ARVEX_VOICE_STRONG", "0.7")
    skill = VoiceEnrolSkill()
    skill.setup(SkillContext(hub=FakeHub()))
    assert skill.cfg.min_speech_rms == 0.05 and skill.cfg.strong == 0.7 and skill.cfg.ok == 0.40


async def test_a_spoken_ready_starts_the_recording_and_a_spoken_cancel_closes(tmp_path):
    skill, ctx, hub, assistant = office(tmp_path, [Capture(speech(0.5), QUIET_ROOM), great(),
                                                    Capture(speech(0.5), QUIET_ROOM)],
                                        listening=True, transcripts=["Ready.", "close that"])
    task = await start(skill, ctx, wait=False)  # it is all over within a few loop turns
    await wait_for(lambda: any(m.get("result") for m in hub.sent))
    assert [m["result"] for m in hub.sent if m.get("phase") == "result"] == ["great"]
    assert await asyncio.wait_for(task, 5) == ve.SAID_NOTHING_SAVED
    assert assistant.transcriber.calls[0][1] == ""  # transcribed locally; only commands, never the reading clips
    assert len(assistant.transcriber.calls) == 2 and not saved(tmp_path)


# --- Assistant.capture, the one new hook ---

async def test_capture_records_one_segment_without_speech_to_text():
    from .test_assistant import FAST_VAD

    hub, mic, stt = RecordingHub(), FakeMic(), FakeTranscriber([])
    assistant = Assistant(hub, FakeBrain(), FakeSynth(), stt, mic, segmenter_config=FAST_VAD, follow_up_seconds=0)
    pump = asyncio.create_task(assistant._mic_router())
    try:
        job = asyncio.create_task(assistant.capture(3.0))
        await wait_for(lambda: assistant._listen_future is not None)
        mic.say(0.6, silence_after=0.6)
        heard = await asyncio.wait_for(job, 5)
        assert heard is not None and len(heard.audio) > 0.5 * 16000 and heard.noise_floor > 0
        assert stt.calls == [] and hub.of_type("level")
        assert mic.muted and assistant._listen_future is None
    finally:
        pump.cancel()
        await asyncio.gather(pump, return_exceptions=True)


async def test_a_second_capture_is_refused_and_the_first_keeps_the_mic():
    from .test_assistant import FAST_VAD

    hub, mic = RecordingHub(), FakeMic()
    assistant = Assistant(hub, FakeBrain(), FakeSynth(), FakeTranscriber([]), mic, segmenter_config=FAST_VAD)
    pump = asyncio.create_task(assistant._mic_router())
    try:
        job = asyncio.create_task(assistant.capture(3.0))
        await wait_for(lambda: assistant._listen_future is not None)
        future = assistant._listen_future
        with pytest.raises(RuntimeError):
            await assistant.capture(1.0)
        assert assistant._listen_future is future  # the first listener still owns the segmenter
        mic.say(0.6, silence_after=0.6)
        assert await asyncio.wait_for(job, 5) is not None
    finally:
        pump.cancel()
        await asyncio.gather(pump, return_exceptions=True)


async def test_capture_gives_up_when_nobody_speaks_and_without_a_mic():
    from .test_assistant import FAST_VAD

    hub, mic = RecordingHub(), FakeMic()
    assistant = Assistant(hub, FakeBrain(), FakeSynth(), FakeTranscriber([]), mic, segmenter_config=FAST_VAD)
    pump = asyncio.create_task(assistant._mic_router())
    try:
        job = asyncio.create_task(assistant.capture(0.3))
        await wait_for(lambda: assistant._listen_future is not None)
        await asyncio.sleep(0.4)  # past the deadline; the next quiet frame ends it
        mic.silence(0.3)
        assert await asyncio.wait_for(job, 5) is None
        assert assistant._listen_future is None
    finally:
        pump.cancel()
        await asyncio.gather(pump, return_exceptions=True)
    assert await Assistant(RecordingHub(), FakeBrain(), FakeSynth()).capture(1.0) is None


# --- the face's hello and the upload route ---

async def client_for(hub):
    client = TestClient(TestServer(create_app(hub)))
    await client.start_server()
    return client


GUARD = {"X-ARVEX": "1"}


async def test_a_reloaded_face_gets_the_open_step_in_its_hello():
    hub = UIHub()
    hub.enrol = {"type": "enrol", "phase": "step", "n": 3, "total": 6, "sentence": "Hello there."}
    client = await client_for(hub)
    try:
        async with client.ws_connect("/ws") as ws:
            assert (await ws.receive_json())["enrol"] == hub.enrol
        hub.enrol = None
        async with client.ws_connect("/ws") as ws:
            assert "enrol" not in await ws.receive_json()
    finally:
        await client.close()


async def test_upload_needs_an_open_session():
    client = await client_for(UIHub())
    try:
        resp = await client.post("/api/voice/enrol", data=wav_bytes(speech()), headers=GUARD)
        assert resp.status == 409
    finally:
        await client.close()


async def test_upload_reaches_the_session_as_audio():
    hub, got = UIHub(), []

    async def slot(audio):
        got.append(audio)
        return True

    hub.enrol_upload = slot
    client = await client_for(hub)
    try:
        resp = await client.post("/api/voice/enrol", data=wav_bytes(speech(seconds=2.0), rate=8000), headers=GUARD)
        assert resp.status == 202
        assert got[0].dtype == np.float32
        assert len(got[0]) == pytest.approx(4.8 * 16000, abs=200)  # 2.4 s of samples written at 8 kHz, then resampled
    finally:
        await client.close()


async def test_upload_refuses_other_origins_and_a_missing_guard_header():
    hub = UIHub()
    hub.enrol_upload = lambda audio: asyncio.sleep(0, True)
    client = await client_for(hub)
    try:
        body = wav_bytes(speech())
        assert (await client.post("/api/voice/enrol", data=body)).status == 403
        evil = {**GUARD, "Origin": "http://evil.example"}
        assert (await client.post("/api/voice/enrol", data=body, headers=evil)).status == 403
        rebinding = {**GUARD, "Host": "evil.example"}
        assert (await client.post("/api/voice/enrol", data=body, headers=rebinding)).status == 403
    finally:
        await client.close()


async def test_upload_of_a_non_wav_is_a_plain_400_and_never_reaches_the_session():
    hub, got = UIHub(), []

    async def slot(audio):
        got.append(audio)
        return True

    hub.enrol_upload = slot
    client = await client_for(hub)
    try:
        resp = await client.post("/api/voice/enrol", data=b"ID3 not a wav at all", headers=GUARD)
        assert resp.status == 400 and "WAV" in await resp.text() and not got
    finally:
        await client.close()


async def test_upload_over_50_mb_is_refused(monkeypatch):
    from arvex import server

    monkeypatch.setattr(server, "MAX_ENROL_UPLOAD", 1024)
    hub = UIHub()
    hub.enrol_upload = lambda audio: asyncio.sleep(0, True)
    client = await client_for(hub)
    try:
        resp = await client.post("/api/voice/enrol", data=b"RIFF" + b"\0" * 4096, headers=GUARD)
        assert resp.status == 413
        async def chunks():  # no Content-Length, so the running count has to catch it
            yield b"\0" * 600
            yield b"\0" * 600

        streamed = await client.post("/api/voice/enrol", data=chunks(), headers=GUARD)
        assert streamed.status == 413
    finally:
        await client.close()
    assert MAX_ENROL_UPLOAD == 50 * 1024 * 1024


async def test_upload_is_refused_when_the_session_is_not_taking_one():
    hub = UIHub()
    hub.enrol_upload = lambda audio: asyncio.sleep(0, False)
    client = await client_for(hub)
    try:
        resp = await client.post("/api/voice/enrol", data=wav_bytes(speech()), headers=GUARD)
        assert resp.status == 409
    finally:
        await client.close()
