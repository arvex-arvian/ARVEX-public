"""ARVEX's own deep voice presets (#514): the presets, ffmpeg shaping, "change voice" and the saved choice."""

import asyncio
import json
import logging
import subprocess
import sys
import types
from pathlib import Path

import numpy as np
import pytest

import arvex
from arvex import config, main, voices
from arvex.assistant import Assistant
from arvex.commands import preset_command, preset_reply
from arvex.tts import KOKORO_FILES, KOKORO_HQ_FILE, KokoroSynthesizer, is_wav
from arvex.voiceclone import NO_LOCAL_VOICE, WHICH_CLONE, WHICH_STOCK, CloneSynthesizer, VoiceSelector
from arvex.voices import PRESETS, audio_filter, next_preset, preset_named, shape

from .fakes import FakeBrain, FakeSynth, RecordingHub
from .test_assistant import wait_for


# --- the presets ------------------------------------------------------------
def test_the_five_picked_voices_are_there_in_order():
    assert [p.key for p in PRESETS] == ["deep", "michael", "clear", "duo", "heavy"]
    assert [p.sample[:2] for p in PRESETS] == ["01", "04", "22", "24", "26"]
    assert len({p.name for p in PRESETS}) == len(PRESETS)
    for preset in PRESETS:
        assert 0.5 <= preset.pitch <= 1.0 and preset.formant in {"preserved", "shifted"}


def test_next_preset_wraps_round():
    assert next_preset(None) is PRESETS[0]
    assert next_preset(PRESETS[0]) is PRESETS[1]
    assert next_preset(PRESETS[-1]) is PRESETS[0]


def test_audio_filter_lowers_pitch_and_adds_clarity_only_when_asked():
    deep, clear = preset_named("deep"), preset_named("clear")
    assert audio_filter(deep).startswith("rubberband=pitch=0.830:formant=preserved")
    assert "equalizer" not in audio_filter(deep)
    assert "equalizer=f=3200" in audio_filter(clear)
    flat = voices.VoicePreset("flat", "Flat", "x", (("am_onyx", 1.0),), 1.0, 1.0)
    assert audio_filter(flat) is None


# --- shaping with ffmpeg (a fake one: tests never run real ffmpeg) -------------
def fake_run(monkeypatch, returncode=0, stdout=None, raises=None):
    calls = []

    def run(args, input, capture_output, timeout, check):
        calls.append(args)
        if raises is not None:
            raise raises
        out = input if stdout is None else stdout
        return subprocess.CompletedProcess(args, returncode, out, b"")

    monkeypatch.setattr(voices.subprocess, "run", run)
    return calls


def test_shape_pipes_float_audio_through_the_filter(monkeypatch):
    calls = fake_run(monkeypatch, stdout=np.full(4, 2.0, dtype=np.float32).tobytes())
    out = shape([0.1, 0.2, 0.3, 0.4], 24000, preset_named("heavy"), ffmpeg="ffmpeg")
    args = calls[0]
    assert args[args.index("-af") + 1] == audio_filter(preset_named("heavy"))
    assert args.count("24000") == 2 and "pipe:0" in args and "pipe:1" in args
    assert np.max(np.abs(out)) == pytest.approx(voices.TARGET_PEAK)  # loud output is brought back down


@pytest.mark.parametrize("kw", [{"returncode": 1}, {"stdout": b""}, {"raises": subprocess.TimeoutExpired("x", 1)}])
def test_shape_failure_is_an_os_error(monkeypatch, kw):
    fake_run(monkeypatch, **kw)
    with pytest.raises(OSError):
        shape([0.1] * 10, 24000, preset_named("deep"), ffmpeg="ffmpeg")


def test_shape_without_ffmpeg_is_an_os_error(monkeypatch):
    monkeypatch.setattr(voices, "ffmpeg_path", lambda: None)
    with pytest.raises(OSError, match="imageio-ffmpeg"):
        shape([0.1] * 10, 24000, preset_named("deep"))


# --- the local voice speaking a preset --------------------------------------
def fake_kokoro(monkeypatch):
    calls = []

    class Kokoro:
        def __init__(self, model_path, voices_path):
            calls.append(("load", Path(model_path).name))

        def get_voice_style(self, name):
            return np.full(4, {"am_onyx": 1.0, "bm_lewis": 3.0, "am_fenrir": 2.0, "am_michael": 5.0}[name])

        def create(self, text, voice, speed=1.0, lang="en-us"):
            calls.append((text, voice if isinstance(voice, str) else float(voice[0]), speed, lang))
            return np.zeros(2400, dtype=np.float32), 24000

    monkeypatch.setitem(sys.modules, "kokoro_onnx", types.SimpleNamespace(Kokoro=Kokoro))
    return calls


def voice_files(folder, hq=False):
    folder.mkdir(parents=True, exist_ok=True)
    for name in KOKORO_FILES + ((KOKORO_HQ_FILE,) if hq else ()):
        (folder / name).write_bytes(b"model")


async def test_preset_blends_styles_and_is_shaped(monkeypatch, tmp_path):
    calls = fake_kokoro(monkeypatch)
    shaped = []
    monkeypatch.setattr("arvex.tts.shape", lambda s, r, p: shaped.append(p.key) or s)
    voice_files(tmp_path, hq=True)
    voice = KokoroSynthesizer(tmp_path, preset=preset_named("duo"))
    assert is_wav(await voice.synthesize("Hello."))
    assert calls == [("load", KOKORO_HQ_FILE), ("Hello.", pytest.approx(2.0), 0.95, "en-us")]  # (1 + 3) / 2
    assert shaped == ["duo"]


async def test_small_model_is_used_when_the_full_one_is_missing(monkeypatch, tmp_path):
    calls = fake_kokoro(monkeypatch)
    voice_files(tmp_path)
    await KokoroSynthesizer(tmp_path, "bm_lewis").synthesize("Hi.")
    assert calls == [("load", KOKORO_FILES[0]), ("Hi.", "bm_lewis", 1.0, "en-gb")]


async def test_shaping_failure_still_speaks_with_one_warning(monkeypatch, tmp_path, caplog):
    fake_kokoro(monkeypatch)

    def broken(samples, rate, preset):
        raise OSError("no ffmpeg")

    monkeypatch.setattr("arvex.tts.shape", broken)
    voice_files(tmp_path)
    voice = KokoroSynthesizer(tmp_path, preset=preset_named("deep"))
    with caplog.at_level(logging.WARNING):
        for _ in range(3):
            assert is_wav(await voice.synthesize("Still talking."))
    assert sum("Couldn't deepen" in r.message for r in caplog.records) == 1


# --- "change voice" ------------------------------------------------------------
@pytest.mark.parametrize("text,want", [
    ("change voice", "next"),
    ("ARVEX, change your voice", "next"),
    ("next voice please", "next"),
    ("try a different voice", "next"),
    ("use the heavy voice", "heavy"),
    ("switch to the Clear voice", "clear"),
    ("switch to voice three", "clear"),
    ("use voice 2", "michael"),
    ("change to the duo voice", "duo"),
])
def test_preset_phrases(text, want):
    assert preset_command(text) == want


@pytest.mark.parametrize("text", [
    "use my voice", "use your normal voice", "change voice to Dilshan", "what voice is this?",
    "which voice are you using",
    "my voice is tired today", "I like your voice", "change the volume", "change your face",
    "can you change your voice for the next story you tell me about the old castle",
])
def test_other_phrases_are_not_preset_commands(text):
    assert preset_command(text) is None


def test_preset_reply_names_the_voice():
    assert preset_reply(preset_named("heavy")) == "Switching to the Heavy voice."


# --- the selector remembers the choice ------------------------------------------
def local_voice(tmp_path, preset="deep"):
    return KokoroSynthesizer(tmp_path / "models", preset=preset_named(preset))


def test_change_voice_cycles_saves_and_survives_a_restart(tmp_path):
    saved = tmp_path / "voice.json"
    local = local_voice(tmp_path)
    selector = VoiceSelector(local, saved_path=saved, local=local)
    assert selector.use_preset("next").key == "michael"
    assert selector.use_preset("heavy").key == "heavy"
    assert json.loads(saved.read_text()) == {"engine": "edge", "preset": "heavy"}
    again = local_voice(tmp_path)  # a restart: ARVEX_VOICE_PRESET says deep, the saved choice wins
    VoiceSelector(again, saved_path=saved, local=again)
    assert again.preset.key == "heavy"


def test_a_bad_saved_preset_is_ignored(tmp_path):
    saved = tmp_path / "voice.json"
    saved.write_text(json.dumps({"engine": "edge", "preset": "robot"}))
    local = local_voice(tmp_path)
    VoiceSelector(local, saved_path=saved, local=local)
    assert local.preset.key == "deep"


def test_preset_none_beats_the_saved_preset(tmp_path):
    saved = tmp_path / "voice.json"
    saved.write_text(json.dumps({"engine": "edge", "preset": "heavy"}))
    local = KokoroSynthesizer(tmp_path / "models", "bm_lewis")  # ARVEX_VOICE_PRESET=none
    VoiceSelector(local, saved_path=saved, local=local)
    assert local.preset is None


def test_switching_clone_on_keeps_the_saved_preset(tmp_path):
    saved = tmp_path / "voice.json"
    folder = tmp_path / "rec"
    folder.mkdir()
    (folder / "me.wav").write_bytes(b"x")
    local = local_voice(tmp_path, "clear")
    clone = CloneSynthesizer(object(), local, folder)
    selector = VoiceSelector(local, clone, saved_path=saved, local=local)
    assert selector.use("clone")
    assert json.loads(saved.read_text()) == {"engine": "clone", "preset": "clear"}
    assert selector.describe() == WHICH_CLONE
    selector.use_preset("next")  # the clone is the last stop, so "change voice" starts the presets again
    assert selector.engine == "edge" and selector.describe() == "I'm using the Deep voice, number 1 of 5."


def test_change_voice_goes_on_to_dilshans_voice_after_the_last_preset(tmp_path):
    folder = tmp_path / "rec"
    folder.mkdir()
    (folder / "me.wav").write_bytes(b"x")
    local = local_voice(tmp_path, "heavy")
    selector = VoiceSelector(local, CloneSynthesizer(object(), local, folder), local=local)
    assert selector.next_is_own()
    selector.use("clone")
    assert not selector.next_is_own()  # from the clone, the round starts again
    assert selector.use_preset("next").key == "deep"


def test_change_voice_skips_dilshans_voice_until_it_is_set_up(tmp_path):
    local = local_voice(tmp_path, "heavy")
    selector = VoiceSelector(local, CloneSynthesizer(object(), local, tmp_path / "empty"), local=local)
    assert not selector.next_is_own()
    assert selector.use_preset("next").key == "deep"


def test_no_local_voice_means_no_presets(tmp_path):
    selector = VoiceSelector(FakeSynth())
    assert selector.use_preset("next") is None
    assert selector.describe() == WHICH_STOCK


async def run_turn(assistant, hub, text, turns_done):
    assistant.ask(text)
    await wait_for(lambda: hub.states().count("idle") > turns_done)


async def test_assistant_changes_voice_and_answers_which_voice(tmp_path):
    local = local_voice(tmp_path)
    selector = VoiceSelector(local, saved_path=tmp_path / "voice.json", local=local)
    selector.synthesize = FakeSynth().synthesize  # no model in tests
    hub = RecordingHub()
    brain = FakeBrain()
    assistant = Assistant(hub, brain, selector, follow_up_seconds=0)
    task = asyncio.create_task(assistant.run())
    try:
        await wait_for(lambda: hub.states() == ["idle"])
        await run_turn(assistant, hub, "ARVEX, change voice", 1)
        await run_turn(assistant, hub, "which voice are you using?", 2)
        spoken = [m["text"] for m in hub.of_type("speak")]
        assert spoken == ["Switching to the Michael voice.", "I'm using the Michael voice, number 2 of 5."]
        assert brain.prompts == []  # handled by ARVEX, not sent to Claude
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_assistant_says_so_when_there_is_no_local_voice():
    hub = RecordingHub()
    assistant = Assistant(hub, FakeBrain(), VoiceSelector(FakeSynth()), follow_up_seconds=0)
    task = asyncio.create_task(assistant.run())
    try:
        await wait_for(lambda: hub.states() == ["idle"])
        await run_turn(assistant, hub, "change voice", 1)
        assert [m["text"] for m in hub.of_type("speak")] == [NO_LOCAL_VOICE]
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


# --- settings -------------------------------------------------------------
@pytest.fixture
def settings_env(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    for name in ("ARVEX_TTS", "ARVEX_VOICE_PRESET"):
        monkeypatch.delenv(name, raising=False)


def test_defaults_are_the_local_deep_voice(settings_env):
    settings = config.Settings.from_env()
    assert settings.tts == "local" and settings.voice_preset == "deep"
    voice_files(settings.local_voice_dir)
    local = main.local_voice_of(main.build_synthesizer(settings))
    assert local.preset.key == "deep"


def test_preset_none_uses_the_plain_local_voice(settings_env, monkeypatch):
    monkeypatch.setenv("ARVEX_VOICE_PRESET", "None")
    settings = config.Settings.from_env()
    assert settings.voice_preset == ""
    voice_files(settings.local_voice_dir)
    assert main.build_stock_synthesizer(settings).preset is None


def test_bad_preset_is_a_clear_error(settings_env, monkeypatch):
    monkeypatch.setenv("ARVEX_VOICE_PRESET", "robot")
    with pytest.raises(ValueError, match="ARVEX_VOICE_PRESET must be one of deep, michael"):
        config.Settings.from_env()


def test_preset_is_listed_in_env_example():
    text = (Path(arvex.__file__).parent.parent / ".env.example").read_text()
    assert "ARVEX_VOICE_PRESET=deep" in text and "ARVEX_TTS=local" in text
