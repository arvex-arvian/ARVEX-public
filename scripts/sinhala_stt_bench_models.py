"""Sinhala speech-to-text bench: the candidate models and the memory meter (moved from sinhala_stt_bench.py, #1772)."""

from __future__ import annotations

import contextlib
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from arvex.audio import SAMPLE_RATE  # noqa: E402

MMS_MODEL = "facebook/mms-1b-all"
MMS_LANGUAGE = "sin"  # MMS adapter code for Sinhala


# ---------------------------------------------------------------- candidates

class Candidate(Protocol):
    name: str
    languages: tuple[str | None, ...]  # what to pass as `language`; None = let the model detect it

    def load(self) -> None: ...
    def transcribe(self, audio: np.ndarray, language: str | None) -> str: ...  # 16 kHz mono float32


@dataclass(frozen=True)
class Spec:
    """What the child process builds. Plain data, so it pickles for a spawned process."""
    kind: str  # "whisper" or "mms"
    name: str  # shown in the table
    model: str  # faster-whisper size, a local CTranslate2 folder, or a Hugging Face id
    device: str = "cuda"
    download: bool = False
    recommendable: bool = True  # False for a model whose licence rules it out (MMS is CC-BY-NC)


class WhisperCandidate:
    languages: tuple[str | None, ...] = ("si", None, "en")

    def __init__(self, spec: Spec) -> None:
        self.name, self._spec, self._model = spec.name, spec, None

    def load(self) -> None:
        from faster_whisper import WhisperModel

        compute = "int8_float16" if self._spec.device == "cuda" else "int8"
        self._model = WhisperModel(self._spec.model, device=self._spec.device, compute_type=compute,
                                   local_files_only=not self._spec.download)

    def transcribe(self, audio: np.ndarray, language: str | None) -> str:
        segments, _info = self._model.transcribe(audio, language=language, beam_size=5, vad_filter=False,
                                                 condition_on_previous_text=False)
        return " ".join(s.text.strip() for s in segments)


class MmsCandidate:
    languages: tuple[str | None, ...] = (MMS_LANGUAGE,)  # the adapter is the language; there is no auto

    def __init__(self, spec: Spec) -> None:
        self.name, self._spec = spec.name, spec
        self._device = spec.device

    def load(self) -> None:
        try:
            import torch
            from transformers import AutoProcessor, Wav2Vec2ForCTC
        except ImportError as exc:
            raise RuntimeError("transformers or torch not installed (pip install -r "
                               "requirements-sinhala-bench.txt)") from exc
        local = not self._spec.download
        self._torch = torch
        # B615: offline from the local cache unless --download, and only the official facebook/mms-1b-all
        self._processor = AutoProcessor.from_pretrained(  # nosec B615
            self._spec.model, target_lang=MMS_LANGUAGE, local_files_only=local)
        model = Wav2Vec2ForCTC.from_pretrained(  # nosec B615
            self._spec.model, target_lang=MMS_LANGUAGE, ignore_mismatched_sizes=True, local_files_only=local)
        if self._device == "cuda" and not torch.cuda.is_available():
            raise RuntimeError("torch has no CUDA here (CPU-only wheel?); run with --device cpu")
        self._model = model.to(self._device).eval()

    def transcribe(self, audio: np.ndarray, language: str | None) -> str:
        inputs = self._processor(audio, sampling_rate=SAMPLE_RATE, return_tensors="pt").to(self._device)
        with self._torch.no_grad():
            logits = self._model(**inputs).logits
        return self._processor.decode(self._torch.argmax(logits, dim=-1)[0])


def make_candidate(spec: Spec) -> Candidate:
    if spec.kind == "mms":
        return MmsCandidate(spec)
    return WhisperCandidate(spec)


def candidate_specs(device: str, fine_tune: Path | None, download: bool) -> list[Spec]:
    specs = [Spec("whisper", "large-v3", "large-v3", device, download),
             Spec("whisper", "large-v3-turbo", "large-v3-turbo", device, download)]
    if fine_tune is not None:
        specs.append(Spec("whisper", f"fine-tune ({fine_tune.name})", str(fine_tune), device, download))
    specs.append(Spec("mms", "mms-1b-all (sin)", MMS_MODEL, device, download, recommendable=False))
    return specs


# ---------------------------------------------------------------- measuring

class _Meter:
    """Peak RAM of a process (and its children) and peak GPU memory in use, sampled from outside."""

    def __init__(self) -> None:
        self.peak_ram = 0
        self.peak_vram: int | None = None
        self._baseline: int | None = None
        self._nvml = None
        try:
            import pynvml  # from nvidia-ml-py, optional

            pynvml.nvmlInit()
            self._nvml = pynvml
            self._handle = pynvml.nvmlDeviceGetHandleByIndex(0)
            self._baseline = self._vram()
        except Exception:  # not installed, no NVIDIA GPU or driver: VRAM shows n/a
            self._nvml = None

    def _vram(self) -> int:
        return int(self._nvml.nvmlDeviceGetMemoryInfo(self._handle).used)

    def sample(self, pid: int) -> None:
        import psutil

        with contextlib.suppress(psutil.Error):
            proc = psutil.Process(pid)
            rss = proc.memory_info().rss + sum(c.memory_info().rss for c in proc.children(recursive=True))
            self.peak_ram = max(self.peak_ram, rss)
        if self._nvml is not None:
            with contextlib.suppress(Exception):
                used = max(0, self._vram() - (self._baseline or 0))
                self.peak_vram = max(self.peak_vram or 0, used)

    def close(self) -> None:
        if self._nvml is not None:
            with contextlib.suppress(Exception):
                self._nvml.nvmlShutdown()
