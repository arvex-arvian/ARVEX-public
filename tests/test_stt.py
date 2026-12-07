import asyncio
import sys
import time
import types
from pathlib import Path

import numpy as np
import pytest

from arvex import stt as stt_module
from arvex.stt import WhisperTranscriber


def install_fake_whisper(monkeypatch, fail_devices=(), fail_transcribe_devices=(), has_gpu=True):
    created = []

    class WhisperModel:
        def __init__(self, name, device, compute_type):
            if device in fail_devices:
                raise RuntimeError("CUDA not available")
            # Like ctranslate2: "auto" picks the GPU when this fake machine has one.
            self.model = types.SimpleNamespace(device="cuda" if device in ("auto", "cuda") and has_gpu else "cpu")
            created.append((name, device, compute_type))

        def transcribe(self, audio, **options):
            time.sleep(0.01)
            if self.model.device in fail_transcribe_devices:
                raise RuntimeError("Library cublas64_12.dll is not found")
            self.options = options
            segments = [types.SimpleNamespace(text=" Hello "), types.SimpleNamespace(text="there. ")]
            return iter(segments), None

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=WhisperModel))
    return created


async def test_transcribes_and_joins_segments(monkeypatch):
    created = install_fake_whisper(monkeypatch)
    stt = WhisperTranscriber("base.en", "auto", "int8")
    text = await stt.transcribe(np.zeros(16000, np.float32), hint="ARVEX")
    assert text == "Hello there."
    assert created == [("base.en", "auto", "int8")]
    assert stt._model.options["initial_prompt"] == "ARVEX"  # the wake-word check: the hint alone
    assert stt._model.options["language"] == "en"
    await stt.transcribe(np.zeros(16000, np.float32))
    assert stt._model.options["initial_prompt"] == "ARVEX, Arvian, Dilshan, Melbourne, Hisense."


async def test_model_loads_once(monkeypatch):
    created = install_fake_whisper(monkeypatch)
    stt = WhisperTranscriber()
    await stt.transcribe(np.zeros(160, np.float32))
    await stt.transcribe(np.zeros(160, np.float32))
    assert len(created) == 1


def test_falls_back_to_cpu(monkeypatch):
    created = install_fake_whisper(monkeypatch, fail_devices=("cuda",))
    WhisperTranscriber("small.en", "cuda", "float16").load()
    assert created == [("small.en", "cpu", "int8")]


async def test_falls_back_to_cpu_when_gpu_fails_mid_transcribe(monkeypatch):
    created = install_fake_whisper(monkeypatch, fail_transcribe_devices=("cuda",))
    stt = WhisperTranscriber("base.en", "auto", "int8")
    assert await stt.transcribe(np.zeros(160, np.float32)) == "Hello there."
    assert created == [("base.en", "auto", "int8"), ("base.en", "cpu", "int8")]
    assert await stt.transcribe(np.zeros(160, np.float32)) == "Hello there."
    assert len(created) == 2


async def test_empty_audio_and_empty_hint(monkeypatch):
    install_fake_whisper(monkeypatch)
    stt = WhisperTranscriber(vocabulary=[])
    assert await stt.transcribe(np.zeros(0, np.float32)) == ""
    await stt.transcribe(np.zeros(160, np.float32), hint="")
    assert stt._model.options["initial_prompt"] is None


async def test_concurrent_calls_share_one_cpu_fallback(monkeypatch):
    created = install_fake_whisper(monkeypatch, fail_transcribe_devices=("cuda",))
    stt = WhisperTranscriber("base.en", "auto", "int8")
    results = await asyncio.gather(*(stt.transcribe(np.zeros(160, np.float32)) for _ in range(3)))
    assert results == ["Hello there."] * 3
    assert [device for _, device, _ in created] == ["auto", "cpu"]


async def test_cpu_errors_are_not_retried(monkeypatch):
    created = install_fake_whisper(monkeypatch, fail_transcribe_devices=("cpu",), has_gpu=False)
    stt = WhisperTranscriber("base.en", "auto", "int8")
    with pytest.raises(RuntimeError):
        await stt.transcribe(np.zeros(160, np.float32))
    assert len(created) == 1


def test_uses_the_downloaded_copy_when_the_model_server_is_unreachable(monkeypatch):
    created = []

    class WhisperModel:
        def __init__(self, name, device, compute_type, local_files_only=False):
            if not local_files_only:
                raise ConnectionError("Server disconnected")
            created.append((name, device, local_files_only))
            self.model = types.SimpleNamespace(device="cpu")

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=WhisperModel))
    WhisperTranscriber("base.en", "cpu", "int8").load()
    assert created == [("base.en", "cpu", True)]


def test_network_error_without_a_downloaded_copy_is_raised(monkeypatch):
    class WhisperModel:
        def __init__(self, name, device, compute_type, local_files_only=False):
            if local_files_only:
                raise FileNotFoundError("not in the cache")
            raise ConnectionError("Server disconnected")

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=WhisperModel))
    with pytest.raises(ConnectionError):
        WhisperTranscriber("base.en", "cpu", "int8").load()


def test_offline_value_error_uses_the_downloaded_copy(monkeypatch):
    # huggingface_hub's offline error subclasses ValueError; it must not be taken for a GPU problem.
    created = []

    class WhisperModel:
        def __init__(self, name, device, compute_type, local_files_only=False):
            if not local_files_only:
                raise ValueError("Cannot find the requested files in the local cache")
            created.append((device, local_files_only))
            self.model = types.SimpleNamespace(device=device)

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=WhisperModel))
    WhisperTranscriber("base.en", "cuda", "float16").load()
    assert created == [("cuda", True)]


async def test_vocabulary_goes_into_the_prompt_and_fixups_correct_mishears(monkeypatch):
    install_fake_whisper(monkeypatch)
    stt = WhisperTranscriber("small.en", vocabulary=["ARVEX", "Arvian"], fixups={"hello": "Hullo"})
    text = await stt.transcribe(np.zeros(16000, np.float32))
    assert text == "Hullo there."
    options = stt._model.options
    assert options["initial_prompt"] == "ARVEX, Arvian." and options["beam_size"] == 5


async def test_a_transcript_that_only_repeats_the_vocabulary_is_dropped(monkeypatch):
    install_fake_whisper(monkeypatch)
    import sys

    real = sys.modules["faster_whisper"].WhisperModel

    class Echoing(real):
        def transcribe(self, audio, **options):
            super().transcribe(audio, **options)
            said = "ARVEX, Arvian, Dilshan, Melbourne, Hisense. Arvian, Dilshan, Melbourne, Hisense."
            return iter([types.SimpleNamespace(text=said)]), None

    monkeypatch.setattr(sys.modules["faster_whisper"], "WhisperModel", Echoing)
    stt = WhisperTranscriber("small.en")
    assert await stt.transcribe(np.zeros(16000, np.float32)) == ""


def test_only_prompt_words_keeps_real_sentences():
    from arvex.stt import DEFAULT_VOCABULARY, _only_prompt_words

    assert _only_prompt_words("Arvian, Dilshan, Melbourne.", DEFAULT_VOCABULARY)
    assert not _only_prompt_words("Arvex, Dilshan.", DEFAULT_VOCABULARY)  # too short to be sure
    assert not _only_prompt_words("Call Dilshan in Melbourne tonight.", DEFAULT_VOCABULARY)


def test_a_long_vocabulary_is_cut_between_words():
    from arvex.stt import MAX_PROMPT_CHARS

    stt = WhisperTranscriber("small.en", vocabulary=[f"Word{i:03d}" for i in range(200)])
    prompt = stt._prompt("")
    assert len(prompt) <= MAX_PROMPT_CHARS and prompt.endswith(".")
    assert all(len(w) == 7 for w in prompt.rstrip(".").split(", "))


async def test_a_model_that_wont_load_falls_back_to_base(monkeypatch):
    created = install_fake_whisper(monkeypatch)
    import sys

    real = sys.modules["faster_whisper"].WhisperModel

    def picky(name, device, compute_type, **kw):
        if name == "small.en":
            raise OSError("can't reach huggingface.co")
        return real(name, device, compute_type)

    monkeypatch.setattr(sys.modules["faster_whisper"], "WhisperModel", picky)
    stt = WhisperTranscriber("small.en")
    assert await stt.transcribe(np.zeros(16000, np.float32)) == "Hello there."
    assert stt.model_name == "base.en" and created[-1][0] == "base.en"


def test_vocabulary_and_fixups_files(tmp_path):
    from arvex.stt import DEFAULT_VOCABULARY, apply_fixups, load_fixups, load_vocabulary

    vocab = tmp_path / "vocabulary.txt"
    vocab.write_text("# my words\nKottu\narvex\n\nWattala\n", encoding="utf-8")
    assert load_vocabulary(vocab) == [*DEFAULT_VOCABULARY, "Kottu", "Wattala"]
    assert load_vocabulary(tmp_path / "missing.txt") == list(DEFAULT_VOCABULARY)
    fixes = tmp_path / "fixups.txt"
    fixes.write_text("acex => ARVEX\nbroken line\nar vian=>Arvian\n", encoding="utf-8")
    fixups = load_fixups(fixes)
    assert fixups == {"acex": "ARVEX", "ar vian": "Arvian"}
    assert apply_fixups("Acex, call Ar Vian. Not acexes.", fixups) == "ARVEX, call Arvian. Not acexes."


def test_a_fixup_with_backslashes_is_plain_text():
    from arvex.stt import apply_fixups

    assert apply_fixups("I code in see sharp", {"see sharp": "C\\#", "code": "\\1"}) == "I \\1 in C\\#"


def _fallback_whisper(monkeypatch, created, wanted_fails):
    class WhisperModel:
        def __init__(self, name, device, compute_type, local_files_only=False):
            if name == "small.en" and wanted_fails:
                wanted_fails.pop()
                raise ConnectionError("can't download")
            created.append(name)
            self.model = types.SimpleNamespace(device="cpu")

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=WhisperModel))


def test_the_wanted_model_is_retried_in_the_background(monkeypatch):
    import time

    created = []
    _fallback_whisper(monkeypatch, created, [1, 1, 1])  # the first load and its local copy fail, then one retry
    stt = WhisperTranscriber("small.en", "cpu", "int8")
    stt.retry_seconds = 0.01
    stt.load()
    assert stt.model_name == "base.en" and stt.wanted_model == "small.en"
    deadline = time.monotonic() + 5
    while stt.model_name != "small.en" and time.monotonic() < deadline:
        time.sleep(0.01)
    assert stt.model_name == "small.en" and created[-1] == "small.en"


def test_a_one_off_transcriber_starts_no_retry(monkeypatch):
    _fallback_whisper(monkeypatch, [], [1, 1])
    stt = WhisperTranscriber("small.en", "cpu", "int8", retry=False)
    started = []
    monkeypatch.setattr(stt, "_start_retry", started.append)
    stt.load()
    assert stt.model_name == "base.en" and started == []


def test_warm_up_runs_silence_through_the_model(monkeypatch):
    install_fake_whisper(monkeypatch)
    transcriber = WhisperTranscriber("small.en", device="cpu")
    seen = []
    monkeypatch.setattr(transcriber, "_run", lambda audio, hint, words, partial=False: seen.append(audio.size))
    transcriber.warm_up()
    assert seen == [16000]


# ---------------------------------------------------------------- bundled models (the offline installer, #92)


def test_a_bundled_model_folder_is_loaded_instead_of_the_name(monkeypatch, tmp_path):
    created = install_fake_whisper(monkeypatch)
    monkeypatch.setattr(stt_module, "WHISPER_DIR", tmp_path)
    WhisperTranscriber("small.en", "cpu", "int8").load()
    assert created[-1][0] == "small.en"  # nothing bundled: the name, as before
    (tmp_path / "small.en").mkdir()
    (tmp_path / "small.en" / "model.bin").write_bytes(b"x")
    WhisperTranscriber("small.en", "cpu", "int8").load()
    assert created[-1][0] == str(tmp_path / "small.en")


async def test_the_cpu_switch_mid_transcribe_keeps_the_bundled_folder(monkeypatch, tmp_path):
    created = install_fake_whisper(monkeypatch, fail_transcribe_devices=("cuda",))
    monkeypatch.setattr(stt_module, "WHISPER_DIR", tmp_path)
    (tmp_path / "small.en").mkdir()
    (tmp_path / "small.en" / "model.bin").write_bytes(b"x")
    await WhisperTranscriber("small.en", "auto", "float16").transcribe(np.zeros(16000, dtype=np.float32))
    assert [c[:2] for c in created] == [(str(tmp_path / "small.en"), "auto"), (str(tmp_path / "small.en"), "cpu")]


def test_bundled_model_needs_the_weights_and_a_plain_name(tmp_path):
    (tmp_path / "small.en").mkdir()
    assert stt_module.bundled_model("small.en", tmp_path) == "small.en"  # an empty folder isn't a model
    (tmp_path / "small.en" / "model.bin").write_bytes(b"x")
    assert stt_module.bundled_model("small.en", tmp_path) == str(tmp_path / "small.en")
    assert stt_module.bundled_model("../small.en", tmp_path / "sub") == "../small.en"


def test_model_on_this_pc(tmp_path):
    bundled, hub = tmp_path / "bundled", tmp_path / "hub"
    assert not stt_module.model_on_this_pc("small.en", bundled, hub)
    snapshot = hub / "models--Systran--faster-whisper-small.en" / "snapshots" / "abc123"
    snapshot.mkdir(parents=True)
    assert not stt_module.model_on_this_pc("small.en", bundled, hub)  # a download that never finished
    (snapshot / "model.bin").write_bytes(b"x")
    assert stt_module.model_on_this_pc("small.en", bundled, hub)
    assert stt_module.cached_model_dir("small.en", hub) == snapshot
    assert not stt_module.model_on_this_pc("medium.en", bundled, hub)
    (bundled / "medium.en").mkdir(parents=True)
    (bundled / "medium.en" / "model.bin").write_bytes(b"x")
    assert stt_module.model_on_this_pc("medium.en", bundled, hub)
    assert stt_module.model_on_this_pc(str(bundled / "medium.en"), tmp_path / "none", hub)  # a folder named directly


def test_hub_dir_follows_the_hugging_face_settings(tmp_path):
    assert stt_module._hub_dir({"HF_HUB_CACHE": str(tmp_path)}) == tmp_path
    assert stt_module._hub_dir({"HF_HOME": str(tmp_path)}) == tmp_path / "hub"
    assert stt_module._hub_dir({}) == Path.home() / ".cache" / "huggingface" / "hub"
