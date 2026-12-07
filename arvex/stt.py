"""Speech-to-text with faster-whisper, running locally (free, no API key).

Split by #1729: the word lists and their files in `stt_words.py`, decoding in `stt_decode.py`. Every name that
moved is imported back here, so `from arvex.stt import X` keeps working.
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from pathlib import Path

import numpy as np

from .stt_decode import Transcriber, Transcript, _confidence, _Decoding, _supports_hotwords  # noqa: F401
from .stt_words import (  # noqa: F401
    DEFAULT_VOCABULARY,
    MAX_PROMPT_CHARS,
    PROMPT_ECHO_MIN_WORDS,
    _build_words,
    _lines,
    _only_prompt_words,
    _raw_lines,
    _Words,
    _write_lines,
    add_word,
    apply_fixups,
    load_fixups,
    load_vocabulary,
    reload_words,
    remove_word,
    set_fixup,
)

log = logging.getLogger(__name__)

CPU_COMPUTE_TYPE = "int8"  # fastest on CPU, used for the fallback
FALLBACK_MODEL = "base.en"  # small and usually already on the PC, if the chosen model can't load
RETRY_WANTED_SECONDS = 120.0  # after a fallback, the wanted model is tried again this often ...
RETRY_WANTED_TIMES = 30  # ... for about an hour
# The offline installer (#92) puts the model in models/whisper/<name>; faster-whisper loads a folder like a name.
WHISPER_DIR = Path(__file__).resolve().parent.parent / "models" / "whisper"


def bundled_model(name: str, models_dir: Path | None = None) -> str:
    """The folder models/whisper/<name> when it holds the model, otherwise `name` itself."""
    folder = (models_dir or WHISPER_DIR) / name
    if re.fullmatch(r"[\w.-]+", name) and (folder / "model.bin").is_file():
        return str(folder)
    return name


def _hub_dir(env: dict[str, str] | None = None) -> Path:
    env = dict(os.environ) if env is None else env
    if env.get("HF_HUB_CACHE"):
        return Path(env["HF_HUB_CACHE"])
    return Path(env["HF_HOME"]) / "hub" if env.get("HF_HOME") else Path.home() / ".cache" / "huggingface" / "hub"


def cached_model_dir(name: str, hub: Path | None = None) -> Path | None:
    """The downloaded copy of a faster-whisper model in the Hugging Face cache, if there is one."""
    repo = name if "/" in name else f"Systran/faster-whisper-{name}"
    snapshots = (hub or _hub_dir()) / f"models--{repo.replace('/', '--')}" / "snapshots"
    found = sorted(p.parent for p in snapshots.glob("*/model.bin"))
    return found[-1] if found else None


def model_on_this_pc(name: str, models_dir: Path | None = None, hub: Path | None = None) -> bool:
    """Whether hearing works with no internet: the model is bundled, is a folder, or is already downloaded."""
    if bundled_model(name, models_dir) != name or (Path(name).is_absolute() and (Path(name) / "model.bin").is_file()):
        return True
    return cached_model_dir(name, hub) is not None


class WhisperTranscriber(_Decoding):
    def __init__(self, model: str = "small.en", device: str = "auto", compute_type: str = "int8",
                 beam_size: int = 5, vocabulary: list[str] | tuple[str, ...] = DEFAULT_VOCABULARY,
                 fixups: dict[str, str] | None = None, cpu_threads: int = 0, retry: bool = True) -> None:
        self.model_name = model
        self.cpu_threads = max(0, cpu_threads)  # 0 = the faster-whisper default
        self.device = device
        self.compute_type = compute_type
        self.beam_size = max(1, beam_size)
        self._words = _build_words(vocabulary, fixups)
        self._hotwords_ok = True
        self._model = None
        self.wanted_model = model  # the model asked for; model_name is the one in use (FALLBACK_MODEL after a fail)
        self.retry_seconds = RETRY_WANTED_SECONDS
        self.retry = retry  # off for one-off transcribers (the accent check): no background thread
        self._lock = threading.Lock()
        # One decode at a time: the model isn't documented as safe for concurrent transcribe calls.
        self._decode_lock = threading.Lock()

    def load(self) -> None:
        """Load the model now (it is otherwise loaded on first use). Downloads it the first time."""
        with self._lock:
            if self._model is not None:
                return
            from faster_whisper import WhisperModel

            log.info("Loading Whisper model %r (first run downloads it)...", self.model_name)
            try:
                self._model = self._load_on_some_device(WhisperModel)
            except Exception as exc:
                if self.model_name == FALLBACK_MODEL:
                    raise
                # Often the bigger model can't download yet: keep listening with the small one.
                log.warning("Whisper model %r didn't load (%s); using %r for now and trying %r again in the "
                            "background.", self.model_name, exc, FALLBACK_MODEL, self.model_name)
                self.wanted_model, self.model_name = self.model_name, FALLBACK_MODEL
                self._model = self._load_on_some_device(WhisperModel)
                if self.retry:
                    self._start_retry(WhisperModel)
            self._hotwords_ok = _supports_hotwords(self._model)
            if not self._hotwords_ok:
                log.info("This faster-whisper has no hotwords option; using the prompt alone.")
            # With "auto", record where the model really runs, so CPU errors aren't mistaken for GPU ones.
            self.device = getattr(getattr(self._model, "model", None), "device", None) or (
                "cpu" if self.device == "auto" else self.device)

    def _start_retry(self, whisper_model) -> None:
        """Keep trying the wanted model in a background thread, and swap it in once it loads (#919): the fallback
        mishears much more, so it must not stay until the next restart."""
        def retry() -> None:
            for _ in range(RETRY_WANTED_TIMES):
                time.sleep(self.retry_seconds)
                try:
                    model = self._load_on_some_device(whisper_model, self.wanted_model)
                except Exception as exc:  # noqa: BLE001 - keep listening with the fallback
                    log.info("Whisper model %r still didn't load (%s).", self.wanted_model, type(exc).__name__)
                    continue
                with self._decode_lock, self._lock:  # never swap under a running decode; same order as decoding
                    name, self.model_name = self.model_name, self.wanted_model
                    self._model = model
                    self._hotwords_ok = _supports_hotwords(model)
                log.info("Whisper model %r is loaded now, instead of %r.", self.wanted_model, name)
                return

        threading.Thread(target=retry, name="whisper-retry", daemon=True).start()

    def _load_on_some_device(self, whisper_model, name: str | None = None):
        try:
            return self._create(whisper_model, self.device, self.compute_type, name)
        except (RuntimeError, ValueError) as exc:
            # Usually a GPU without the right CUDA libraries, or a wrong model or compute type setting.
            log.warning("Whisper on %s failed (%s); trying CPU. If this persists, check ARVEX_WHISPER_* "
                        "settings.", self.device, exc)
            return self._create(whisper_model, "cpu", CPU_COMPUTE_TYPE, name)

    def _create(self, whisper_model, device: str, compute_type: str, name: str | None = None):
        name = bundled_model(name or self.model_name)
        try:
            return whisper_model(name, device=device, compute_type=compute_type, **self._extra())
        except Exception as exc:  # often the model server can't be reached, so try the copy on this PC
            try:
                model = whisper_model(name, device=device, compute_type=compute_type,
                                      local_files_only=True, **self._extra())
            except Exception as local_exc:
                log.debug("The copy on this PC didn't load either: %s", local_exc)
                raise exc from None
            log.warning("Couldn't reach the model server (%s); using the copy already on this PC.", exc)
            return model

    def _extra(self) -> dict:
        return dict(cpu_threads=self.cpu_threads) if self.cpu_threads else {}

    def _decode(self, audio: np.ndarray, hint: str, words: _Words, partial: bool = False) -> Transcript:
        self.load()
        audio = np.asarray(audio, dtype=np.float32)
        if audio.size == 0:
            return Transcript("", 0.0)
        with self._decode_lock:
            try:
                return self._run(audio, hint, words, partial)
            except RuntimeError as exc:
                # A GPU can load fine and only fail on first use (e.g. a missing cuBLAS DLL).
                if self.device == "cpu":
                    raise
                log.warning("Whisper on %s failed while transcribing (%s); switching to CPU", self.device, exc)
                from faster_whisper import WhisperModel

                with self._lock:
                    self.device = "cpu"
                    self._model = WhisperModel(bundled_model(self.model_name), device="cpu",
                                               compute_type=CPU_COMPUTE_TYPE, **self._extra())
                return self._run(audio, hint, words, partial)
