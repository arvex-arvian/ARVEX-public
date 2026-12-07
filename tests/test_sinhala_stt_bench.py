"""Sinhala speech-to-text bench (#68): scoring, clip pairing and carrying on past a failed model. No models, no GPU."""

import os
import sys
import time
import types
import wave
from pathlib import Path

import numpy as np
import pytest

from scripts import sinhala_stt_bench as bench
from scripts.sinhala_stt_bench import Clip, Row, Spec

ROOT = Path(__file__).resolve().parent.parent


def write_wav(path: Path, seconds: float = 1.0, rate: int = 16000, channels: int = 1) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = (np.zeros(int(seconds * rate) * channels)).astype("<i2").tobytes()
    with wave.open(str(path), "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(pcm)


def pair(folder: Path, name: str, text: str, **wav) -> None:
    write_wav(folder / f"{name}.wav", **wav)
    (folder / f"{name}.txt").write_text(text, encoding="utf-8")


# ---------------------------------------------------------------- normalising and scoring

def test_normalise_composes_sinhala_vowel_signs_so_spelling_variants_match():
    decomposed = "කො"  # ක + ෙ + ා, typed as two signs
    composed = "කො"  # කො, one sign
    assert decomposed != composed
    assert bench.normalise_si(decomposed) == bench.normalise_si(composed) == composed


def test_normalise_drops_zero_width_joiners_punctuation_and_case():
    assert bench.normalise_si("ශ්‍රී  ලංකා, Chrome  එක open කරන්න!") == "ශ්රී ලංකා chrome එක open කරන්න"
    assert bench.normalise_si("෴ ඔව්‌.") == "ඔව්"  # kunddaliya and ZWNJ go too


def test_score_counts_words_and_characters_without_spaces():
    # characters: chrome 6 + එක 2 + open 4 + කරන්න 5
    assert bench.score("Chrome එක open කරන්න", "chrome, එක open කරන්න.") == (0, 4, 0, 17)
    word_errors, words, char_errors, chars = bench.score("ab cd", "ab ce")
    assert (word_errors, words, char_errors, chars) == (1, 2, 1, 4)
    assert bench.score("ab cd", "")[:2] == (2, 2)  # nothing heard: every word deleted
    assert bench.score("ab", "ab xy")[0] == 1  # an extra word is an error too


# ---------------------------------------------------------------- pairing clips

def test_pair_clips_takes_good_pairs_with_their_category_and_warns_about_the_rest(tmp_path):
    pair(tmp_path / "pure", "01", "ඔව්", seconds=2.0)
    pair(tmp_path / "mixed", "01", "Chrome එක open කරන්න")
    pair(tmp_path, "top", "හරි")
    write_wav(tmp_path / "pure" / "no-text.wav")
    (tmp_path / "pure" / "no-audio.txt").write_text("x", encoding="utf-8")
    pair(tmp_path / "pure", "empty", "  \n")
    pair(tmp_path / "pure", "8k", "x", rate=8000)
    pair(tmp_path / "pure", "stereo", "x", channels=2)
    (tmp_path / "pure" / "broken.wav").write_bytes(b"not a wav")
    (tmp_path / "pure" / "broken.txt").write_text("x", encoding="utf-8")

    clips, warnings = bench.pair_clips(tmp_path)

    assert [(c.path.relative_to(tmp_path).as_posix(), c.category, c.seconds) for c in clips] == [
        ("mixed/01.wav", "mixed", 1.0), ("pure/01.wav", "pure", 2.0), ("top.wav", "clips", 1.0)]
    assert clips[0].reference == "Chrome එක open කරන්න"
    text = "\n".join(warnings)
    for name in ("no-text.wav", "no-audio.txt", "empty.wav", "8k.wav", "stereo.wav", "broken.wav"):
        assert name in text
    assert len(warnings) == 6


def test_pair_clips_reads_a_reference_saved_with_a_bom(tmp_path):
    write_wav(tmp_path / "a.wav")
    (tmp_path / "a.txt").write_bytes("﻿ඔව්".encode())
    assert bench.pair_clips(tmp_path)[0][0].reference == "ඔව්"


# ---------------------------------------------------------------- one model, with a fake

class FakeCandidate:
    def __init__(self, answers: dict[str, str], languages=("si", None, "en"), fail_language="nothing") -> None:
        self.name, self.languages = "fake", languages
        self.answers, self.fail_language = answers, fail_language
        self.calls: list[tuple[float, str | None]] = []
        self.loaded = False

    def load(self) -> None:
        self.loaded = True

    def transcribe(self, audio: np.ndarray, language):
        if language == self.fail_language:
            raise MemoryError("CUDA out of memory")
        self.calls.append((float(audio[0]), language))
        return self.answers[float(audio[0])]


def clips_and_reader():
    clips = [Clip(Path("p1.wav"), "ඔව් හරි", "pure", 5.0), Clip(Path("m1.wav"), "Chrome එක open", "mixed", 5.0)]
    ids = {Path("p1.wav"): 1.0, Path("m1.wav"): 2.0}
    return clips, (lambda path: np.array([ids[path]], dtype=np.float32))


class StepClock:
    """Each decode takes 1 s."""

    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        self.t += 1.0
        return self.t


def test_run_candidate_scores_per_language_and_category_and_skips_en_on_pure_clips():
    clips, read = clips_and_reader()
    fake = FakeCandidate({1.0: "ඔව් හරි", 2.0: "ක්‍රෝම් එක open"})
    rows = {(r.language, r.category): r for r in bench.run_candidate(fake, clips, read, StepClock())}

    assert fake.loaded
    assert set(rows) == {("si", "pure"), ("si", "mixed"), ("si", "all"), ("auto", "pure"), ("auto", "mixed"),
                         ("auto", "all"), ("en", "mixed"), ("en", "all")}
    assert rows["si", "pure"].wer == 0.0
    assert rows["si", "mixed"].wer == pytest.approx(100 / 3)
    assert rows["si", "all"].wer == pytest.approx(20.0)  # 1 error in 5 words, not the mean of the two
    assert rows["si", "all"].clips == 2 and rows["en", "all"].clips == 1
    assert rows["si", "all"].sec_per_clip == pytest.approx(1.0)
    assert rows["si", "all"].rtf == pytest.approx(0.2)
    # the warm-up decode runs first, untimed; "en" never touches the pure clip
    assert fake.calls[0] == (1.0, "si")
    assert (1.0, "en") not in fake.calls


def test_a_decode_failure_loses_only_that_language():
    clips, read = clips_and_reader()
    fake = FakeCandidate({1.0: "ඔව් හරි", 2.0: "Chrome එක open"}, fail_language="en")
    rows = bench.run_candidate(fake, clips, read, StepClock())
    errors = [r for r in rows if r.error]
    assert [(r.language, r.error) for r in errors] == [("en", "MemoryError: CUDA out of memory")]
    assert any(r.language == "si" and r.category == "all" and r.error is None for r in rows)


# ---------------------------------------------------------------- the whole bench and the recommendation

def row(model, wer, sec, language="si", category="all", clip_seconds=5.0, **kw) -> Row:
    return Row(model, language, category, clips=20, wer=wer, sec_per_clip=sec, rtf=sec / clip_seconds, **kw)


def test_recommend_takes_the_most_accurate_fast_enough_model_and_the_faster_one_on_a_tie():
    rows = [row("slow-best", 10.0, 2.5), row("good", 15.0, 1.25), row("nearly", 15.8, 0.5),
            row("worse", 30.0, 0.25), row("good", 12.0, 1.0, category="pure")]
    assert bench.recommend(rows).model == "nearly"


def test_recommend_ignores_errors_en_rows_and_models_whose_licence_rules_them_out():
    rows = [row("mms", 1.0, 0.5, recommendable=False), row("en-only", 1.0, 0.5, language="en"),
            row("broken", 0.0, 0.0, error="crashed"), row("ok", 40.0, 1.5, language="auto")]
    assert bench.recommend(rows).model == "ok"
    assert bench.recommend([row("slow", 5.0, 1.55)]) is None


def test_the_speed_bar_is_seconds_per_clip_not_rtf():
    # short commands: 1.4 s for a 4 s clip is RTF 0.35 but still inside 1.5 s per clip
    assert bench.recommend([row("short-clips", 10.0, 1.4, clip_seconds=4.0)]).model == "short-clips"
    # long sentences: 1.9 s for a 7 s clip is RTF 0.27 but too slow per clip
    assert bench.recommend([row("long-clips", 10.0, 1.9, clip_seconds=7.0)]) is None


def test_run_bench_carries_on_after_a_model_fails_and_says_so():
    said = []
    specs = [Spec("whisper", "a", "a"), Spec("whisper", "b", "b"), Spec("mms", "c", "c", recommendable=False)]

    def run(spec, clips):
        if spec.name == "a":
            return [Row("a", "-", "all", error="RuntimeError: transformers or torch not installed")]
        return [row(spec.name, 10.0, 0.5, recommendable=spec.recommendable)]

    result = bench.run_bench(specs, [], said.append, run)
    assert [r.model for r in result.rows] == ["a", "b", "c"]
    assert result.recommended.model == "b"
    assert any("a: RuntimeError" in s and "carrying on" in s for s in said)
    table = bench.render(result.rows)
    assert "error: RuntimeError: transformers or torch not installed" in table
    assert "licence: not recommendable" in table


def test_candidate_specs_cover_the_ticket_models_offline_by_default(tmp_path):
    specs = bench.candidate_specs("cuda", tmp_path / "whisper-si", download=False)
    assert [s.model for s in specs] == ["large-v3", "large-v3-turbo", str(tmp_path / "whisper-si"), bench.MMS_MODEL]
    assert not any(s.download for s in specs)
    assert [s.recommendable for s in specs] == [True, True, True, False]
    assert len(bench.candidate_specs("cpu", None, download=False)) == 3


def test_mms_without_its_packages_fails_with_a_plain_message(monkeypatch):
    import builtins

    real = builtins.__import__

    def no_transformers(name, *args, **kwargs):
        if name in ("torch", "transformers"):
            raise ImportError(name)
        return real(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_transformers)
    with pytest.raises(RuntimeError, match="not installed"):
        bench.MmsCandidate(Spec("mms", "mms", bench.MMS_MODEL)).load()


# ---------------------------------------------------------------- the child process

class FakeMeter:
    def __init__(self) -> None:
        self.peak_ram, self.peak_vram = 300 * 2**20, None

    def sample(self, pid: int) -> None:
        pass

    def close(self) -> None:
        pass


def child_rows(spec, clips, results) -> None:
    results.put(("rows", [Row(spec.name, "si", "all", clips=1, wer=5.0, rtf=0.1)]))


def child_fails(spec, clips, results) -> None:
    raise RuntimeError("boom")  # dies with a traceback and exit code 1, puts nothing


def child_crashes(spec, clips, results) -> None:
    os._exit(3)


def child_hangs(spec, clips, results) -> None:
    time.sleep(60)


def test_run_isolated_returns_the_child_rows_with_the_measured_peaks():
    rows = bench.run_isolated(Spec("whisper", "ok", "ok"), [], 30, child_rows, FakeMeter)
    assert [(r.model, r.wer, r.peak_ram_mb, r.peak_vram_mb, r.error) for r in rows] == [("ok", 5.0, 300, None, None)]


@pytest.mark.parametrize("target, expected", [(child_fails, "crashed (exit code 1)"),
                                              (child_crashes, "crashed (exit code 3)")])
def test_run_isolated_turns_a_dead_child_into_an_error_row(target, expected):
    rows = bench.run_isolated(Spec("mms", "bad", "bad", recommendable=False), [], 30, target, FakeMeter)
    assert [(r.model, r.error, r.recommendable) for r in rows] == [("bad", expected, False)]


def test_run_isolated_stops_a_hung_child_at_the_timeout():
    start = time.monotonic()
    rows = bench.run_isolated(Spec("whisper", "hang", "hang"), [], 1.0, child_hangs, FakeMeter)
    assert rows[0].error == "timed out after 1 s"
    assert time.monotonic() - start < 20


class FakeNvml:
    """Stands in for pynvml: GPU memory in use is read from `used`, a list of bytes values in order."""

    def __init__(self, used, fail_init=False) -> None:
        self.used, self.fail_init, self.shut = list(used), fail_init, False

    def nvmlInit(self):
        if self.fail_init:
            raise RuntimeError("NVML Shared Library Not Found")

    def nvmlDeviceGetHandleByIndex(self, index):
        return index

    def nvmlDeviceGetMemoryInfo(self, handle):
        return types.SimpleNamespace(used=self.used.pop(0))

    def nvmlShutdown(self):
        self.shut = True


def test_meter_reports_peak_vram_above_the_baseline_and_never_below_zero(monkeypatch):
    mb = 2**20
    nvml = FakeNvml([1000 * mb, 3000 * mb, 3900 * mb, 2000 * mb])  # baseline, then three samples
    monkeypatch.setitem(sys.modules, "pynvml", nvml)
    meter = bench._Meter()
    for _ in range(3):
        meter.sample(os.getpid())
    meter.close()
    assert meter.peak_vram == 2900 * mb  # 3900 - 1000, not the device total
    assert meter.peak_ram > 0 and nvml.shut

    nvml = FakeNvml([2000 * mb, 1500 * mb])  # something else freed memory during the run
    monkeypatch.setitem(sys.modules, "pynvml", nvml)
    meter = bench._Meter()
    meter.sample(os.getpid())
    assert meter.peak_vram == 0


@pytest.mark.parametrize("nvml", [None, FakeNvml([], fail_init=True)])
def test_meter_shows_no_vram_without_nvml_or_when_it_fails_to_start(monkeypatch, nvml):
    monkeypatch.setitem(sys.modules, "pynvml", nvml)  # None makes `import pynvml` raise ImportError
    meter = bench._Meter()
    meter.sample(os.getpid())
    meter.close()
    assert meter.peak_vram is None and meter.peak_ram > 0
    rows = bench.run_isolated(Spec("whisper", "ok", "ok"), [], 30, child_rows, lambda: meter)
    assert rows[0].peak_vram_mb is None


def test_the_child_runs_offline_unless_download_is_asked(monkeypatch):
    class Results:
        def put(self, item):
            self.item = item

    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    monkeypatch.delenv("TRANSFORMERS_OFFLINE", raising=False)
    monkeypatch.setattr(bench, "make_candidate", lambda spec: FakeCandidate({}))
    results = Results()
    bench._child(Spec("whisper", "x", "x"), [], results)
    assert os.environ["HF_HUB_OFFLINE"] == "1" and os.environ["TRANSFORMERS_OFFLINE"] == "1"
    assert results.item == ("rows", [])

    monkeypatch.delenv("HF_HUB_OFFLINE")
    monkeypatch.setattr(bench, "make_candidate", lambda spec: (_ for _ in ()).throw(OSError("no model in cache")))
    bench._child(Spec("whisper", "x", "x", download=True), [], results)
    assert "HF_HUB_OFFLINE" not in os.environ
    assert results.item == ("error", "OSError: no model in cache")


# ---------------------------------------------------------------- command line and repo hygiene

def test_main_with_no_folder_or_no_clips_says_so_and_runs_nothing(tmp_path):
    said = []
    ran = []
    assert bench.main([str(tmp_path / "missing")], said.append, lambda _p: False, lambda s, c: ran.append(s)) == 1
    assert bench.main([str(tmp_path)], said.append, lambda _p: False, lambda s, c: ran.append(s)) == 1
    assert ran == [] and "No clips folder" in said[0] and "No usable clips" in said[1]


def test_main_prints_the_table_and_warns_when_arvex_is_running(tmp_path, monkeypatch):
    monkeypatch.setattr(bench, "_arvex_port", lambda: 8765)
    pair(tmp_path / "pure", "01", "ඔව්")
    said = []

    def run(spec, clips):
        assert len(clips) == 1
        return [row(spec.name, 10.0, 1.0 if spec.name == "large-v3-turbo" else 2.5)]

    assert bench.main([str(tmp_path), "--device", "cpu"], said.append, lambda _p: True, run) == 0
    out = "\n".join(said)
    assert "ARVEX is running" in out
    assert "| large-v3-turbo | si | all |" in out
    assert "Best within the bar on cpu: large-v3-turbo" in out


def test_main_says_plainly_when_no_model_is_fast_enough(tmp_path, monkeypatch):
    monkeypatch.setattr(bench, "_arvex_port", lambda: None)
    pair(tmp_path, "01", "ඔව්")
    said = []
    assert bench.main([str(tmp_path)], said.append, lambda _p: False, lambda s, c: [row(s.name, 5.0, 4.5)]) == 0
    assert "No allowed model met the bar (1.5 s per clip) on cuda" in said[-1]


def test_main_fails_and_says_nothing_ran_when_every_allowed_model_errors(tmp_path, monkeypatch):
    monkeypatch.setattr(bench, "_arvex_port", lambda: None)
    pair(tmp_path, "01", "ඔව්")

    def run(spec, clips):  # only MMS runs, and its licence rules it out, so nothing usable was measured
        if spec.kind == "mms":
            return [row(spec.name, 5.0, 0.5, recommendable=False)]
        return [Row(spec.name, "-", "all", error="RuntimeError: Library cublas64_12.dll is not found")]

    said = []
    assert bench.main([str(tmp_path)], said.append, lambda _p: False, run) == 1
    assert "No allowed model ran on cuda, see the error rows" in said[-1]
    assert not any("met the bar" in s for s in said)


def test_the_cpu_fallback_is_judged_on_its_own_bar(tmp_path, monkeypatch):
    monkeypatch.setattr(bench, "_arvex_port", lambda: None)
    pair(tmp_path, "01", "ඔව්")
    for device, expected in (("cuda", "No allowed model met the bar (1.5 s per clip)"),
                             ("cpu", "Best within the bar on cpu")):
        said = []
        assert bench.main([str(tmp_path), "--device", device], said.append, lambda _p: False,
                          lambda s, c: [row(s.name, 5.0, 2.5)]) == 0
        assert expected in said[-1]


def test_a_real_run_with_no_models_downloaded_stays_offline_and_reports_every_model(tmp_path, monkeypatch):
    """The real child processes and loaders against an empty model cache: each model is an error row, none is
    fetched, and the run still finishes with a plain answer."""
    monkeypatch.setenv("HF_HOME", str(tmp_path / "hf"))
    monkeypatch.setattr(bench, "_arvex_port", lambda: None)
    pair(tmp_path / "clips" / "pure", "01", "ඔව්")
    said = []
    assert bench.main([str(tmp_path / "clips"), "--device", "cpu"], said.append, lambda _p: False) == 1
    out = "\n".join(said)
    for name in ("large-v3", "large-v3-turbo", "mms-1b-all (sin)"):
        assert f"| {name} | - | all | - |" in out
    assert out.count("carrying on with the rest") == 3
    assert "No allowed model ran on cpu" in out
    assert not list((tmp_path / "hf").rglob("*.bin")) and not list((tmp_path / "hf").rglob("*.safetensors"))


def test_default_folder_is_under_local_app_data_outside_the_repo(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert bench.default_folder() == tmp_path / "ARVEX" / "sinhala-bench"


def test_clips_folder_is_git_ignored_and_the_heavy_packages_stay_optional():
    assert "sinhala-bench*/" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    runtime = (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
    assert "transformers" not in runtime and "torch" not in runtime
    optional = (ROOT / "requirements-sinhala-bench.txt").read_text(encoding="utf-8").lower()
    assert "transformers" in optional and "nvidia-ml-py" in optional
