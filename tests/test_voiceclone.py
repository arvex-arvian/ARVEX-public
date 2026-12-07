"""Speaking in Dilshan's voice: engine choice, fallback, streaming, commands and the safety guard."""

import ast
import asyncio
import logging
import sys
import threading
import time
import types
from pathlib import Path

import numpy as np
import pytest

import arvex
from arvex import config, main, voiceclone_openvoice
from arvex.assistant import Assistant
from arvex.commands import voice_command
from arvex.tts import is_wav
from arvex.voiceclone import (
    NOT_SET_UP,
    USING_CLONE,
    USING_STOCK,
    CloneSynthesizer,
    VoiceSelector,
    find_recording,
)
from arvex.voiceclone_openvoice import OpenVoiceEngine

from .fakes import FakeBrain, FakeSynth, RecordingHub
from .test_assistant import wait_for


class FakeEngine:
    def __init__(self, fail_load=False, fail_on=None, empty_on=None, block_on=None):
        self.fail_load = fail_load
        self.fail_on = fail_on
        self.empty_on = empty_on
        self.block_on = block_on  # text to hold until `release` is set
        self.release = threading.Event()
        self.loads = 0
        self.rendered = []
        self.finished = []

    def load(self):
        self.loads += 1
        if self.fail_load:
            raise RuntimeError("model missing")

    def render(self, text):
        self.rendered.append(text)
        if text == self.fail_on:
            raise RuntimeError("engine crashed")
        if text == self.block_on:
            assert self.release.wait(5)
        self.finished.append(text)
        if text == self.empty_on:
            return [], 22050
        return [0.1] * 2205, 22050


@pytest.fixture
def voice_dir(tmp_path):
    folder = tmp_path / "voice"
    folder.mkdir()
    (folder / "me.wav").write_bytes(b"RIFF----WAVE")  # only its presence matters to the fake engine
    return folder


def make(engine, voice_dir, **kw):
    stock = FakeSynth()
    return CloneSynthesizer(engine, stock, voice_dir, **kw), stock


async def test_clone_speaks_wav_from_the_engine(voice_dir):
    clone, stock = make(FakeEngine(), voice_dir)
    audio = await clone.synthesize("Good day.")
    assert is_wav(audio)
    assert stock.texts == []


async def test_load_failure_falls_back_with_one_warning(voice_dir, caplog):
    engine = FakeEngine(fail_load=True)
    clone, stock = make(engine, voice_dir)
    with caplog.at_level(logging.WARNING, logger="arvex.voiceclone"):
        for sentence in ("One.", "Two.", "Three."):
            assert not is_wav(await clone.synthesize(sentence))
    assert stock.texts == ["One.", "Two.", "Three."]
    assert engine.loads == 1  # not retried per sentence
    assert len([r for r in caplog.records if r.name == "arvex.voiceclone"]) == 1
    assert not clone.ready


async def test_mid_reply_failure_falls_back_for_that_sentence_only(voice_dir, caplog):
    clone, stock = make(FakeEngine(fail_on="Two."), voice_dir)
    with caplog.at_level(logging.WARNING, logger="arvex.voiceclone"):
        results = [await clone.synthesize(s) for s in ("One.", "Two.", "Three.")]
    assert [is_wav(r) for r in results] == [True, False, True]
    assert stock.texts == ["Two."]
    assert len([r for r in caplog.records if r.name == "arvex.voiceclone"]) == 1


async def test_empty_audio_falls_back(voice_dir):
    clone, stock = make(FakeEngine(empty_on="Hmm."), voice_dir)
    assert not is_wav(await clone.synthesize("Hmm."))
    assert stock.texts == ["Hmm."]


async def test_slow_sentence_falls_back_after_the_timeout(voice_dir):
    engine = FakeEngine(block_on="Slow.")
    clone, stock = make(engine, voice_dir, timeout=0.05)
    try:
        assert not is_wav(await clone.synthesize("Slow."))
    finally:
        engine.release.set()
    assert stock.texts == ["Slow."]


async def test_after_a_slow_sentence_the_next_one_does_not_wait_behind_it(voice_dir, caplog):
    engine = FakeEngine(block_on="Slow.")
    clone, stock = make(engine, voice_dir, timeout=0.05)
    with caplog.at_level(logging.INFO, logger="arvex.voiceclone"):
        try:
            assert not is_wav(await clone.synthesize("Slow."))
            started = asyncio.get_running_loop().time()
            assert not is_wav(await clone.synthesize("Next."))  # the slow one still holds the engine
            assert asyncio.get_running_loop().time() - started < 0.04
        finally:
            engine.release.set()
    assert stock.texts == ["Slow.", "Next."]
    lines = [r.getMessage() for r in caplog.records]
    assert any("5-character sentence" in line for line in lines)
    assert not any("Slow." in line or "Next." in line for line in lines)  # the words stay out of the log
    for _ in range(100):  # once the slow one is done, the voice is used again
        if "Slow." in engine.finished:
            break
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.01)
    assert is_wav(await clone.synthesize("Back."))


def test_a_sentence_may_take_about_as_long_as_it_takes_to_say():
    clone = CloneSynthesizer(FakeEngine(), FakeSynth(), Path("."), timeout=voiceclone_openvoice.CLONE_TIMEOUT,
                             base=voiceclone_openvoice.CLONE_BASE_SECONDS,
                             per_char=voiceclone_openvoice.SECONDS_PER_CHAR)
    assert clone.time_for("Yes.") < 2  # a short sentence never stalls the reply
    assert 3 < clone.time_for("x" * 60) < 6
    assert clone.time_for("x" * 1000) == voiceclone_openvoice.CLONE_TIMEOUT


async def test_a_sentence_waiting_its_turn_gets_its_full_time_once_it_starts(voice_dir):
    class SlowEngine(FakeEngine):
        def render(self, text):
            time.sleep(0.15)  # each under the 0.3 s a sentence may take
            return super().render(text)

    clone = CloneSynthesizer(SlowEngine(), FakeSynth(), voice_dir, timeout=2.0, base=0.3)
    # Made ahead, as the assistant does: the third waits about 0.3 s for its turn, then renders in time.
    audio = await asyncio.gather(*(clone.synthesize(text) for text in ("One.", "Two.", "Three.")))
    assert all(is_wav(clip) for clip in audio)


def test_ready_needs_recording_and_package(tmp_path, voice_dir):
    stock = FakeSynth()
    assert CloneSynthesizer(FakeEngine(), stock, voice_dir).ready
    assert not CloneSynthesizer(FakeEngine(), stock, tmp_path / "nowhere").ready
    assert not CloneSynthesizer(FakeEngine(), stock, voice_dir, package="no_such_package_xyz").ready
    assert find_recording(tmp_path / "nowhere") is None


def test_selector_starts_on_edge_and_says_so_once_when_clone_is_not_set_up(tmp_path):
    clone, _ = make(FakeEngine(), tmp_path / "nowhere")
    selector = VoiceSelector(FakeSynth(), clone, "clone")
    assert selector.engine == "edge"
    assert selector.take_notice()
    assert selector.take_notice() is None


def test_selector_starts_on_clone_when_ready(voice_dir):
    clone, _ = make(FakeEngine(), voice_dir)
    assert VoiceSelector(FakeSynth(), clone, "clone").engine == "clone"
    assert VoiceSelector(FakeSynth(), clone, "edge").engine == "edge"


async def test_selector_routes_by_engine(voice_dir):
    clone, stock_inner = make(FakeEngine(), voice_dir)
    stock = FakeSynth()
    selector = VoiceSelector(stock, clone)
    assert not is_wav(await selector.synthesize("Stock."))
    assert selector.use("clone")
    await clone._warming  # switching starts loading the clone in the background
    assert is_wav(await selector.synthesize("Clone."))
    assert selector.use("edge")
    assert stock.texts == ["Stock."]


async def test_sentence_one_audio_is_ready_before_sentence_two_finishes(voice_dir):
    engine = FakeEngine(block_on="Second sentence here.")
    clone, _ = make(engine, voice_dir, timeout=10)
    hub = RecordingHub()
    assistant = Assistant(hub, FakeBrain("First sentence here. Second sentence here."),
                          VoiceSelector(FakeSynth(), clone, "clone"), follow_up_seconds=0)
    task = asyncio.create_task(assistant.run())
    try:
        await wait_for(lambda: hub.states() == ["idle"])
        assistant.ask("Hello")
        await wait_for(lambda: len(hub.of_type("speak")) == 1)
        assert "Second sentence here." not in engine.finished  # sentence 2 is still being made
        engine.release.set()
        await wait_for(lambda: len(hub.of_type("speak")) == 2)
    finally:
        engine.release.set()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.parametrize("text", ["ARVEX, use my voice", "use my voice", "Please switch to my voice",
                                  "arvex speak in my voice", "use my own voice", "change voice to Dilshan",
                                  "ARVEX, use Dilshan's voice", "switch to Dilshan voice",
                                  "set the voice to Dilshan", "change voice to my voice"])
def test_clone_phrases(text):
    assert voice_command(text) == "clone"


@pytest.mark.parametrize("text", ["ARVEX, use your normal voice", "use your normal voice",
                                  "switch to your normal voice", "go back to your usual voice",
                                  "switch back to your normal voice", "change back to the normal voice"])
def test_normal_voice_phrases(text):
    assert voice_command(text) == "edge"


@pytest.mark.parametrize("text", ["what voice is this", "I like my voice", "use my laptop", "what's the time",
                                  "is that my voice on the recording", "what does Dilshan's voice sound like",
                                  "tell Dilshan about the voice", "change my voice memo name",
                                  "set my voice memo to private"])
def test_other_phrases_are_not_voice_commands(text):
    assert voice_command(text) is None


async def run_turn(assistant, hub, text, turns_done):
    assistant.ask(text)
    await wait_for(lambda: hub.states().count("idle") > turns_done)


async def test_voice_commands_switch_and_confirm(voice_dir):
    clone, _ = make(FakeEngine(), voice_dir)
    selector = VoiceSelector(FakeSynth(), clone)
    hub = RecordingHub()
    brain = FakeBrain()
    assistant = Assistant(hub, brain, selector, follow_up_seconds=0)
    task = asyncio.create_task(assistant.run())
    try:
        await wait_for(lambda: hub.states() == ["idle"])
        await run_turn(assistant, hub, "ARVEX, use my voice", 1)
        assert selector.engine == "clone"
        await run_turn(assistant, hub, "ARVEX, use your normal voice", 2)
        assert selector.engine == "edge"
        spoken = [m["text"] for m in hub.of_type("speak")]
        assert spoken == [USING_CLONE, USING_STOCK]
        assert brain.prompts == []  # handled by ARVEX, not sent to Claude
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_clone_not_set_up_says_so_and_stays_on_edge(tmp_path):
    clone, _ = make(FakeEngine(), tmp_path / "nowhere")
    selector = VoiceSelector(FakeSynth(), clone)
    hub = RecordingHub()
    assistant = Assistant(hub, FakeBrain(), selector, follow_up_seconds=0)
    task = asyncio.create_task(assistant.run())
    try:
        await wait_for(lambda: hub.states() == ["idle"])
        await run_turn(assistant, hub, "use my voice", 1)
        assert selector.engine == "edge"
        assert " ".join(m["text"] for m in hub.of_type("speak")) == NOT_SET_UP
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_startup_notice_is_spoken_once(tmp_path):
    clone, _ = make(FakeEngine(), tmp_path / "nowhere")
    selector = VoiceSelector(FakeSynth(), clone, "clone")
    hub = RecordingHub()
    brain = FakeBrain("Certainly.")
    assistant = Assistant(hub, brain, selector, follow_up_seconds=0)
    task = asyncio.create_task(assistant.run())
    try:
        await wait_for(lambda: hub.states() == ["idle"])
        await run_turn(assistant, hub, "Hello", 1)
        await run_turn(assistant, hub, "Hello again", 2)
        spoken = [m["text"] for m in hub.of_type("speak")]
        assert sum("isn't set up" in s for s in spoken) == 1
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


# --- settings -------------------------------------------------------------
@pytest.fixture
def settings_env(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.delenv("ARVEX_TTS_ENGINE", raising=False)
    monkeypatch.delenv("ARVEX_VOICE_DATA_DIR", raising=False)


def test_engine_defaults_to_edge(settings_env):
    settings = config.Settings.from_env()
    assert settings.tts_engine == "edge"
    assert settings.voice_data_dir == config.PROJECT_ROOT / "data/voice"


def test_engine_clone_is_accepted(settings_env, monkeypatch):
    monkeypatch.setenv("ARVEX_TTS_ENGINE", "Clone")
    assert config.Settings.from_env().tts_engine == "clone"


def test_bad_engine_is_a_clear_error(settings_env, monkeypatch):
    monkeypatch.setenv("ARVEX_TTS_ENGINE", "robot")
    with pytest.raises(ValueError, match="ARVEX_TTS_ENGINE must be edge or clone"):
        config.Settings.from_env()


def test_clone_base_voice_defaults_to_lewis_and_is_checked(settings_env, monkeypatch):
    monkeypatch.delenv("ARVEX_CLONE_BASE_VOICE", raising=False)
    settings = config.Settings.from_env()
    assert settings.clone_base_voice == "bm_lewis"
    assert settings.clone_model_dir == config.PROJECT_ROOT / "models/openvoice"
    monkeypatch.setenv("ARVEX_CLONE_BASE_VOICE", "../x")
    with pytest.raises(ValueError, match="ARVEX_CLONE_BASE_VOICE"):
        config.Settings.from_env()


def test_engine_is_listed_in_env_example():
    text = (Path(arvex.__file__).parent.parent / ".env.example").read_text()
    assert "ARVEX_TTS_ENGINE=edge" in text
    assert "ARVEX_CLONE_BASE_VOICE=" in text and "ARVEX_CLONE_MODEL_DIR=" in text


# --- safety: the clone is for ARVEX's replies to Dilshan only -----------------
def test_outbound_voice_is_never_the_clone(settings_env, monkeypatch, tmp_path):
    monkeypatch.setenv("ARVEX_TTS_ENGINE", "clone")
    settings = config.Settings.from_env()
    (settings.voice_data_dir).mkdir(parents=True)
    (settings.voice_data_dir / "me.wav").write_bytes(b"x")
    outbound = main.outbound_synthesizer(settings)
    assert not isinstance(outbound, (VoiceSelector, CloneSynthesizer))
    assert not hasattr(outbound, "clone") and not hasattr(outbound, "use")


def test_spoken_replies_use_the_selector(settings_env):
    assert isinstance(main.build_synthesizer(config.Settings.from_env()), VoiceSelector)


def test_only_the_assistant_and_main_import_the_clone():
    allowed = {"main", "assistant"}
    startup_allowed = {"voice", "serving"}  # the voices moved out of main.py (#1631); serving checks for the selector
    offenders = []
    for path in Path(arvex.__file__).parent.rglob("*.py"):
        if path.stem.startswith("voiceclone") or path.stem in allowed:
            continue
        if path.parent.name == "startup" and path.stem in startup_allowed:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.ImportFrom):
                names = [node.module or ""] + [a.name for a in node.names]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            if any("voiceclone" in n for n in names):
                offenders.append(str(path))
    assert offenders == []


def test_openvoice_adapter_refuses_a_missing_recording(tmp_path):
    with pytest.raises(FileNotFoundError):
        OpenVoiceEngine(tmp_path).reference()


def test_openvoice_adapter_reads_only_inside_the_voice_folder(tmp_path):
    outside = tmp_path / "secret.wav"
    outside.write_bytes(b"x")
    folder = tmp_path / "voice"
    folder.mkdir()
    try:
        (folder / "link.wav").symlink_to(outside)
    except OSError:
        pytest.skip("symlinks not available")
    with pytest.raises(PermissionError):
        OpenVoiceEngine(folder).reference()


class FakeBase:
    """Stands in for OpenVoice's OpenVoiceBaseClass, which (at the pinned commit) rejects enable_watermark."""

    def __init__(self, config_path, device="cuda:0"):
        assert device == "cpu"
        self.hps = type("H", (), {"data": type("D", (), {"sampling_rate": 22050})})()
        self.extracted = []


class FakeConverter(FakeBase):
    """Stands in for ToneColorConverter: no torch, no model."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)  # like the real one, so enable_watermark would fail here
        raise AssertionError("would load the wavmark model")

    def load_ckpt(self, path):
        assert path.endswith("checkpoint.pth")

    def extract_se(self, refs):
        self.extracted.append(refs[0])
        return f"se{len(self.extracted)}"

    def convert(self, audio, src_se, tgt_se, tau):
        assert (src_se, tgt_se, tau) == ("se2", "se1", 0.3)  # the base voice's timbre swapped for Dilshan's
        assert audio.read(4) == b"RIFF"
        return np.full(2205, 2.0, dtype=np.float32)


class FakeKokoro:
    def __init__(self):
        self.said = []

    def create(self, text, voice, speed, lang):
        self.said.append((text, voice))
        return np.zeros(0 if text == "..." else 2400, dtype=np.float32), 24000


def openvoice_setup(tmp_path, monkeypatch):
    voice = tmp_path / "voice"
    voice.mkdir()
    (voice / "my-voice.wav").write_bytes(b"x")
    models = tmp_path / "openvoice"
    (models / "converter").mkdir(parents=True)
    for name in ("config.json", "checkpoint.pth"):
        (models / "converter" / name).write_text("{}")
    api = types.ModuleType("openvoice.api")
    api.ToneColorConverter = FakeConverter
    api.OpenVoiceBaseClass = FakeBase
    monkeypatch.setitem(sys.modules, "openvoice", types.ModuleType("openvoice"))
    monkeypatch.setitem(sys.modules, "openvoice.api", api)
    kokoro = FakeKokoro()
    monkeypatch.setattr(voiceclone_openvoice, "load_kokoro", lambda folder: kokoro)
    return OpenVoiceEngine(voice, models, tmp_path / "kokoro"), kokoro


def test_openvoice_engine_speaks_kokoro_in_dilshans_timbre(tmp_path, monkeypatch):
    engine, kokoro = openvoice_setup(tmp_path, monkeypatch)
    engine.load()
    assert engine._converter.watermark_model is None
    assert engine._converter.extracted[0].endswith("my-voice.wav")
    samples, rate = engine.render("Good evening.")
    assert rate == 22050 and float(np.max(samples)) == pytest.approx(0.9)  # loud output is scaled down
    assert kokoro.said[-1] == ("Good evening.", "bm_lewis")


def test_openvoice_engine_returns_nothing_for_silence(tmp_path, monkeypatch):
    engine, _ = openvoice_setup(tmp_path, monkeypatch)
    engine.load()
    assert len(engine.render("...")[0]) == 0


def test_openvoice_engine_needs_the_converter_files(tmp_path, monkeypatch):
    engine, _ = openvoice_setup(tmp_path, monkeypatch)
    (engine.model_dir / "converter" / "checkpoint.pth").unlink()
    with pytest.raises(FileNotFoundError):
        engine.load()
    clone = CloneSynthesizer(engine, FakeSynth(), engine.voice_dir)
    assert not clone.ready  # so "use my voice" says it isn't set up instead of failing later
    assert not VoiceSelector(FakeSynth(), clone).use("clone")


def test_openvoice_engine_refuses_to_render_before_loading(tmp_path, monkeypatch):
    engine, _ = openvoice_setup(tmp_path, monkeypatch)
    with pytest.raises(RuntimeError):
        engine.render("Hello.")


async def test_switching_to_the_clone_loads_it_in_the_background(voice_dir):
    engine = FakeEngine(block_on="load")
    engine.load = lambda: (engine.release.wait(5), setattr(engine, "loads", engine.loads + 1))
    clone, stock = make(engine, voice_dir)
    selector = VoiceSelector(stock, clone)
    assert selector.use("clone")
    try:
        await clone.synthesize("While loading.")  # the normal voice, not a 10 s wait behind the load
        assert stock.texts == ["While loading."]
    finally:
        engine.release.set()
    await clone._warming
    assert engine.loads == 1
    await clone.synthesize("Loaded.")
    assert engine.finished == ["Loaded."] and stock.texts == ["While loading."]
