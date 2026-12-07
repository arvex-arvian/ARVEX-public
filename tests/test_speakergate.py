"""Only listen to enrolled voices (#253). Fake embeddings: no mic, speakers, model download or API key."""

import asyncio
import logging
import time

import numpy as np
import pytest

import arvex.assistant as module
from arvex import speakergate
from arvex.assistant import Assistant
from arvex.media import HOLD_SECONDS, NoMedia, WindowsMediaProbe, make_probe
from arvex.ownvoice import OwnVoiceConfig, OwnVoiceFilter
from arvex.skills import SkillContext, find_skill
from arvex.skills.voicegate import CANT, VoiceGateSkill
from arvex.speakergate import ANYONE, ENROLLED, GateConfig, SpeakerGate
from arvex.voiceid import EMBEDDING_FILE, PROFILE
from arvex.wake import WakeWordMatcher

from .fakes import FakeBrain, FakeMic, FakeSynth, FakeTranscriber, RecordingHub
from .test_assistant import FAST_VAD, running, wait_for  # noqa: F401  (running is a fixture)

SR = 16000
DILSHAN = (1.0, 0.0, 0.0)
ADULT = (0.3, 0.95, 0.0)  # cosine 0.3 with Dilshan
CHILD = (0.2, 0.0, 0.98)
TV = (0.1, 0.0, 0.0, 0.99)
ARVEX = (0.0, 0.0, 1.0)
CLOSE = (0.5, 0.87, 0.0)  # cosine 0.5 with Dilshan: passes 0.40, fails the media 0.55


def vec(values):
    return np.array(values + (0.0,) * (4 - len(values)), dtype=np.float32)


class FakeVerifier:
    """Returns `self.voice` for every clip, so a test chooses who 'spoke'."""

    def __init__(self, voice=DILSHAN, delay=0.0, fail=False):
        self.voice, self.delay, self.fail = voice, delay, fail
        self.calls = 0

    def embed(self, audio, sr=SR):
        self.calls += 1
        if self.delay:
            time.sleep(self.delay)
        if self.fail:
            raise RuntimeError("model crashed")
        return vec(self.voice)


class FakeMedia:
    def __init__(self, playing=None):
        self.value = playing

    def playing(self):
        if isinstance(self.value, Exception):
            raise self.value
        return self.value


def enrol(tmp_path, name=PROFILE, voice=DILSHAN):
    folder = tmp_path / name
    folder.mkdir(parents=True, exist_ok=True)
    np.save(folder / EMBEDDING_FILE, vec(voice))


def audio(seconds=2.0):
    return np.full(int(seconds * SR), 0.1, dtype=np.float32)


def make_gate(tmp_path, voice=DILSHAN, mode=ENROLLED, media=None, verifier=None, clock=lambda: 1000.0, **config):
    enrol(tmp_path)
    verifier = verifier or FakeVerifier(voice)
    gate = SpeakerGate(GateConfig(mode, **config), verifier, tmp_path, media, clock)
    return gate, verifier


async def verdict(gate, clip=None, trusted=False):
    check = gate.begin(audio() if clip is None else clip, trusted)
    if check is None:
        return None
    return await check.verdict()


# --- the gate on its own -------------------------------------------------------------------------------------


async def test_dilshan_passes(tmp_path):
    gate, _ = make_gate(tmp_path, DILSHAN)
    assert await verdict(gate) is None
    assert gate.ignored == []


@pytest.mark.parametrize("voice", [ADULT, CHILD, TV, ARVEX])
async def test_another_adult_a_child_the_tv_and_arvex_are_ignored(tmp_path, voice, caplog):
    gate, _ = make_gate(tmp_path, voice)
    with caplog.at_level(logging.INFO):
        ignored = await verdict(gate)
    assert ignored is not None and ignored.score < 0.4 and not ignored.media
    assert f"ignored an unknown voice (score {ignored.score:.2f})" in caplog.text


async def test_the_arvex_profile_is_not_an_enrolled_voice(tmp_path):
    gate, _ = make_gate(tmp_path, ARVEX)
    enrol(tmp_path, "arvex", ARVEX)  # ARVEX's own voiceprint sits next to Dilshan's
    assert await verdict(gate) is not None


async def test_the_best_of_all_enrolled_profiles_counts(tmp_path):
    gate, _ = make_gate(tmp_path, CHILD)
    assert await verdict(gate) is not None
    enrol(tmp_path, "mira", CHILD)  # a family profile (#254) is enrolled now
    assert await verdict(gate) is None


async def test_anyone_mode_never_checks(tmp_path):
    gate, verifier = make_gate(tmp_path, TV, mode=ANYONE)
    assert gate.begin(audio()) is None
    assert verifier.calls == 0


async def test_a_trusted_turn_is_never_checked(tmp_path):
    gate, verifier = make_gate(tmp_path, TV)
    assert gate.begin(audio(), trusted=True) is None
    assert verifier.calls == 0


async def test_a_clip_under_06_seconds_passes_without_scoring(tmp_path):
    gate, verifier = make_gate(tmp_path, TV)
    assert gate.begin(audio(0.5)) is None
    assert verifier.calls == 0


async def test_only_the_first_15_seconds_are_scored(tmp_path):
    seen = []

    class Spy(FakeVerifier):
        def embed(self, clip, sr=SR):
            seen.append(len(clip))
            return super().embed(clip, sr)

    gate, _ = make_gate(tmp_path, verifier=Spy(DILSHAN))
    await verdict(gate, audio(6.0))
    assert seen == [int(1.5 * SR)]


async def test_media_playing_uses_the_stricter_threshold(tmp_path):
    gate, _ = make_gate(tmp_path, CLOSE, media=FakeMedia(True))
    ignored = await verdict(gate)
    assert ignored is not None and ignored.media and ignored.score == 0.5


@pytest.mark.parametrize("media", [FakeMedia(False), FakeMedia(None), FakeMedia(RuntimeError("COM")), NoMedia()])
async def test_without_media_or_when_it_cannot_tell_the_normal_threshold_is_used(tmp_path, media):
    gate, _ = make_gate(tmp_path, CLOSE, media=media)
    assert await verdict(gate) is None


async def test_the_thresholds_come_from_config(tmp_path):
    gate, _ = make_gate(tmp_path, CLOSE, threshold=0.6)
    assert await verdict(gate) is not None


async def test_a_missing_verifier_listens_to_anyone_and_warns_once(tmp_path, caplog):
    with caplog.at_level(logging.WARNING):
        gate = SpeakerGate(GateConfig(ENROLLED), None, None)
        assert gate.mode == ANYONE and gate.begin(audio()) is None
        assert gate.begin(audio()) is None
    assert caplog.text.count("listening to anyone") == 1


async def test_a_crashing_verifier_passes_and_warns_once(tmp_path, caplog):
    gate, _ = make_gate(tmp_path, verifier=FakeVerifier(fail=True))
    with caplog.at_level(logging.WARNING):
        assert await verdict(gate) is None
        assert await verdict(gate) is None
    assert caplog.text.count("The voice check failed") == 1
    assert gate.ignored == []


async def test_a_slow_check_times_out_and_passes(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(speakergate, "WAIT_SECONDS", 0.05)
    gate, _ = make_gate(tmp_path, TV, verifier=FakeVerifier(TV, delay=0.4))
    with caplog.at_level(logging.WARNING):
        started = time.monotonic()
        assert await verdict(gate) is None
    assert time.monotonic() - started < 0.3
    assert "too slow" in caplog.text


async def test_nobody_enrolled_passes_everything(tmp_path):
    gate = SpeakerGate(GateConfig(ENROLLED), FakeVerifier(TV), tmp_path)  # no profile on disk
    assert await verdict(gate) is None


async def test_a_corrupt_profile_is_skipped(tmp_path):
    gate, _ = make_gate(tmp_path, TV)
    (tmp_path / PROFILE / EMBEDDING_FILE).write_bytes(b"not numpy")
    assert await verdict(gate) is None


async def test_the_last_five_ignored_voices_are_kept_newest_first(tmp_path):
    now = [0.0]
    gate, _ = make_gate(tmp_path, ADULT, clock=lambda: now[0])
    for i in range(7):
        now[0] = float(i)
        await verdict(gate)
    assert [i.at for i in gate.ignored] == [6.0, 5.0, 4.0, 3.0, 2.0]
    event = gate.event()
    assert event["type"] == "voices_ignored" and len(event["items"]) == 5
    assert set(event["items"][0]) == {"at", "score", "media"}  # no audio, text or names


async def test_set_mode_needs_a_verifier_and_a_dilshan_profile(tmp_path):
    gate, _ = make_gate(tmp_path, TV)
    assert gate.set_mode(ANYONE) and gate.mode == ANYONE
    assert gate.set_mode(ENROLLED) and gate.mode == ENROLLED
    assert not gate.set_mode("everyone")
    (tmp_path / PROFILE / EMBEDDING_FILE).unlink()
    gate.set_mode(ANYONE)
    assert not gate.set_mode(ENROLLED) and gate.mode == ANYONE
    assert not SpeakerGate(GateConfig(ANYONE), None, None).set_mode(ENROLLED)


# --- ARVEX's own voice shares the voiceprint -----------------------------------------------------------------


async def test_the_own_voice_filter_reuses_the_gates_voiceprint(tmp_path):
    gate, verifier = make_gate(tmp_path, ARVEX)
    own = OwnVoiceFilter(OwnVoiceConfig(), verifier, tmp_path)
    own._arvex, own._ready_key, own._voice_key = vec(ARVEX), "edge:deep", "edge:deep"
    own.clip_started("Something ARVEX said just now")
    check = gate.begin(audio())
    echo = own.begin(audio(), own.now(), check.vector)
    assert await echo.verdict("an unrelated command") == "voiceprint"
    assert verifier.calls == 1  # the model ran once for both checks


# --- media probe ---------------------------------------------------------------------------------------------


def test_the_media_probe_hears_sound_and_forgets_it_after_the_hold(monkeypatch):
    now = [100.0]
    monkeypatch.setattr("arvex.media.POLL_SECONDS", 0.01)
    peaks = iter([0.0, 0.5])
    probe = WindowsMediaProbe(clock=lambda: now[0], read_peak=lambda: next(peaks, 0.0))
    assert probe.playing() is None  # not started
    probe.start()
    deadline = time.monotonic() + 2
    while probe.playing() is not True and time.monotonic() < deadline:
        time.sleep(0.01)
    assert probe.playing() is True
    now[0] += HOLD_SECONDS + 1
    assert probe.playing() is False
    probe.stop()


def test_the_media_probe_leaves_out_arvexs_own_voice(monkeypatch):
    monkeypatch.setattr("arvex.media.POLL_SECONDS", 0.01)
    reads = []
    probe = WindowsMediaProbe(ignore=lambda: True, read_peak=lambda: reads.append(1) or 1.0)
    probe.start()
    time.sleep(0.15)
    probe.stop()
    assert reads == [] and probe.playing() is False


def test_a_probe_that_cannot_open_the_meter_cannot_tell(monkeypatch):
    def broken():
        raise OSError("no output device")

    probe = WindowsMediaProbe(read_peak=broken)
    probe.start()
    deadline = time.monotonic() + 2
    while not probe._broken and time.monotonic() < deadline:
        time.sleep(0.01)
    assert probe.playing() is None


def test_off_windows_there_is_no_probe(monkeypatch):
    monkeypatch.setattr("arvex.media.sys.platform", "linux")
    assert make_probe().playing() is None


# --- the skill -----------------------------------------------------------------------------------------------


class _Holder:
    def __init__(self, gate):
        self.speaker_gate = gate


def skill_ctx(gate):
    return SkillContext(assistant=_Holder(gate))


@pytest.mark.parametrize("text, request_", [
    ("Who did you hear?", "who"), ("ARVEX, who did you hear?", "who"), ("listen to anyone", ANYONE),
    ("Arvex, listen to anyone please", ANYONE), ("only listen to me", ENROLLED),
    ("Hey Arvex, only listen to me.", ENROLLED),
])
def test_the_skill_matches_its_commands(text, request_):
    assert find_skill([VoiceGateSkill()], text)[1] == request_


@pytest.mark.parametrize("text", ["who did you hear say that I should listen to anyone who knocks",
                                  "can you listen to me while I read this", "who is the president"])
def test_the_skill_ignores_everything_else(text):
    assert find_skill([VoiceGateSkill()], text) is None


async def test_who_did_you_hear_speaks_the_last_three(tmp_path):
    now = [1000.0]
    gate, _ = make_gate(tmp_path, ADULT, clock=lambda: now[0], media=FakeMedia(False))
    skill = VoiceGateSkill()
    assert "haven't ignored anyone" in await skill.run(skill_ctx(gate), "who")
    for media in (False, False, True, False):
        gate._media = FakeMedia(media)
        now[0] += 60
        await verdict(gate)
    now[0] += 5
    said = await skill.run(skill_ctx(gate), "who")
    assert said.startswith("I ignored 3 voices lately.")
    assert said.count("score 0.30") == 3
    assert said.count("while media was playing") == 1
    assert "a few seconds ago" in said and "minutes ago" not in said.split("a few seconds ago")[0]


async def test_listen_to_anyone_and_only_me_switch_the_mode_and_confirm(tmp_path):
    gate, _ = make_gate(tmp_path, TV)
    skill = VoiceGateSkill()
    assert "listen to anyone" in await skill.run(skill_ctx(gate), ANYONE)
    assert gate.mode == ANYONE
    assert "only listen to you" in await skill.run(skill_ctx(gate), ENROLLED)
    assert gate.mode == ENROLLED


async def test_only_me_without_a_voiceprint_says_it_cannot(tmp_path):
    gate = SpeakerGate(GateConfig(ANYONE), FakeVerifier(), tmp_path)  # nothing enrolled
    assert await VoiceGateSkill().run(skill_ctx(gate), ENROLLED) == CANT
    assert gate.mode == ANYONE


# --- in the assistant ----------------------------------------------------------------------------------------


def build(running, tmp_path, stt, wake=None, media=None, **kwargs):  # noqa: F811
    hub, mic = RecordingHub(), FakeMic()
    brain = FakeBrain("Certainly, sir.")
    verifier = FakeVerifier(DILSHAN)
    gate, _ = make_gate(tmp_path, verifier=verifier, media=media)
    assistant = running(Assistant(hub, brain, FakeSynth(), FakeTranscriber(stt), mic, wake, FAST_VAD,
                                  speaker_gate=gate, own_voice=OwnVoiceFilter(OwnVoiceConfig(window_seconds=0)),
                                  **kwargs))
    return hub, mic, brain, assistant, verifier


async def test_a_stranger_after_the_wake_word_is_dropped_silently(running, tmp_path, caplog, monkeypatch):  # noqa: F811
    monkeypatch.setattr(module, "UNMUTE_GUARD_SECONDS", 0.0)
    secret = "Arvex, tell me the secret code"
    hub, mic, brain, assistant, verifier = build(running, tmp_path, [secret], WakeWordMatcher(), follow_up_seconds=0)
    await wait_for(lambda: hub.states() == ["idle"])
    verifier.voice = TV
    with caplog.at_level(logging.DEBUG):
        mic.say(0.8, silence_after=0.6)
        await wait_for(lambda: len(assistant.speaker_gate.ignored) == 1)
        await asyncio.sleep(0.15)
    assert brain.prompts == [] and hub.states() == ["idle"]  # no turn, the face never moved
    assert "ignored an unknown voice" in caplog.text and "secret" not in caplog.text
    assert hub.of_type("voices_ignored")[-1]["items"][0]["media"] is False


async def test_the_wake_word_from_dilshan_still_wakes(running, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(module, "UNMUTE_GUARD_SECONDS", 0.0)
    hub, mic, brain, assistant, _ = build(running, tmp_path, ["Arvex, what time is it?"], WakeWordMatcher(),
                                          follow_up_seconds=0)
    await wait_for(lambda: hub.states() == ["idle"])
    mic.say(0.8, silence_after=0.6)
    await wait_for(lambda: brain.prompts == ["what time is it"])
    assert assistant.speaker_gate.ignored == []


async def test_overheard_chatter_without_the_wake_word_never_waits_on_the_gate(running, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(module, "UNMUTE_GUARD_SECONDS", 0.0)
    hub, mic, brain, assistant, verifier = build(running, tmp_path, ["and then he said no"], WakeWordMatcher(),
                                                  follow_up_seconds=0)
    verifier.voice = TV
    await wait_for(lambda: hub.states() == ["idle"])
    mic.say(0.8, silence_after=0.6)
    await wait_for(lambda: len(assistant.transcriber.calls) == 1)
    await asyncio.sleep(0.1)
    assert assistant.speaker_gate.ignored == [] and brain.prompts == []  # not a wake: nothing to ignore


async def test_the_hotkey_turn_counts_as_dilshan_whoever_speaks(running, tmp_path):  # noqa: F811
    hub, mic, brain, assistant, verifier = build(running, tmp_path, ["What time is it?"], follow_up_seconds=0)
    verifier.voice = TV
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.8, silence_after=0.6)
    await wait_for(lambda: brain.prompts == ["What time is it?"])
    assert assistant.speaker_gate.ignored == [] and verifier.calls == 0


async def test_a_stranger_in_the_follow_up_is_dropped_and_the_timer_does_not_move(
        running, tmp_path, monkeypatch, caplog):  # noqa: F811
    monkeypatch.setattr(module, "UNMUTE_GUARD_SECONDS", 0.0)
    hub, mic, brain, assistant, verifier = build(running, tmp_path, ["What time is it?", "Buy the blue one"],
                                                  follow_up_seconds=1.0)
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("hello there")
    await wait_for(lambda: hub.state == "listening")
    deadline = assistant._listen_deadline
    verifier.voice = TV
    with caplog.at_level(logging.DEBUG):
        mic.say(0.8, silence_after=0.6)
        await wait_for(lambda: len(assistant.speaker_gate.ignored) == 1)
        await asyncio.sleep(0.1)
        assert brain.prompts == ["hello there"] and assistant._listen_deadline == deadline
        await wait_for(lambda: hub.states()[-1] == "idle")
    assert "Buy the blue one" not in caplog.text and "What time is it" not in caplog.text
    assert brain.prompts == ["hello there"]
    sent = [m for m in hub.of_type("transcript") if m["role"] == "user"]
    assert [m["text"] for m in sent] == ["hello there"]  # the stranger's words never reached the face either


async def test_a_dead_verifier_in_the_assistant_listens_as_anyone(running, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(module, "UNMUTE_GUARD_SECONDS", 0.0)
    hub, mic, brain, assistant, verifier = build(running, tmp_path, ["What time is it?"], follow_up_seconds=3)
    verifier.fail = True
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("hello")
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.8, silence_after=0.6)
    await wait_for(lambda: brain.prompts == ["hello", "What time is it?"])


# --- config and wiring ---------------------------------------------------------------------------------------


def settings(monkeypatch, tmp_path, **env):
    from arvex.config import Settings

    for key in ("ARVEX_LISTEN_TO", "ARVEX_VOICE_MATCH_THRESHOLD", "ARVEX_VOICE_MATCH_THRESHOLD_MEDIA"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("ARVEX_VOICE_DIR", str(tmp_path))
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    return Settings.from_env(tmp_path / "missing.env")


def test_the_defaults_are_in_config(monkeypatch, tmp_path):
    s = settings(monkeypatch, tmp_path)
    assert (s.listen_to, s.voice_match_threshold, s.voice_match_threshold_media) == ("", 0.40, 0.55)


def test_listen_to_is_read_and_a_bad_value_means_unset(monkeypatch, tmp_path, caplog):
    assert settings(monkeypatch, tmp_path, ARVEX_LISTEN_TO="Anyone").listen_to == "anyone"
    assert settings(monkeypatch, tmp_path, ARVEX_LISTEN_TO="nobody").listen_to == ""
    assert "ARVEX_LISTEN_TO" in caplog.text


def test_unset_means_enrolled_only_once_dilshan_has_enrolled(monkeypatch, tmp_path):
    from arvex.main import build_speaker_gate

    s = settings(monkeypatch, tmp_path)
    own = OwnVoiceFilter()
    assert build_speaker_gate(s, FakeVerifier(), own).mode == ANYONE  # nothing changes before he enrols
    enrol(tmp_path)
    assert build_speaker_gate(s, FakeVerifier(), own).mode == ENROLLED
    anyone = settings(monkeypatch, tmp_path, ARVEX_LISTEN_TO="anyone")
    assert build_speaker_gate(anyone, FakeVerifier(), own).mode == ANYONE
    assert build_speaker_gate(s, None, own).mode == ANYONE  # no torch or speechbrain: warns, listens to anyone
