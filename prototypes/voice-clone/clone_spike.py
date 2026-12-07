"""Throwaway spike (#128): compare free, local voice clone engines on one recording.

    python prototypes/voice-clone/clone_spike.py path/to/voice.wav [--engines xtts,f5] [--out DIR]

Reads a WAV file by path. Never opens the microphone, never uses a cloud service.
Nothing in arvex/ imports this file.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Protocol

HERE = Path(__file__).parent
DEFAULT_OUT = HERE / "samples"  # git-ignored

SENTENCES = {
    "short": "Good evening, sir.",
    "medium": "I have checked your calendar, and you have a meeting at three o'clock this afternoon.",
    "long": (
        "The weather in London is cloudy with a light breeze, so you may want to take a jacket, "
        "and I have moved your reminder about the report to tomorrow morning, as you asked."
    ),
}


class EngineUnavailable(Exception):
    pass


class Engine(Protocol):
    name: str
    device: str  # "GPU" or "CPU", set by load()

    def load(self) -> None: ...

    def speak(self, text: str, reference: Path, out_path: Path) -> float:
        """Write a WAV to out_path and return seconds until the first audio was available."""
        ...


def _device() -> str:
    try:
        import torch
    except ImportError as exc:
        raise EngineUnavailable("torch is not installed") from exc
    return "GPU" if torch.cuda.is_available() else "CPU"


class XTTSEngine:
    """XTTS-v2 through coqui-tts. Not streaming here, so first audio = the whole sentence."""

    name = "xtts-v2"

    def load(self) -> None:
        try:
            from TTS.api import TTS
        except ImportError as exc:
            raise EngineUnavailable("coqui-tts is not installed") from exc
        self.device = _device()
        self._tts = TTS("tts_models/multilingual/multi-lingual/xtts_v2").to("cuda" if self.device == "GPU" else "cpu")

    def speak(self, text: str, reference: Path, out_path: Path) -> float:
        start = time.perf_counter()
        self._tts.tts_to_file(text=text, speaker_wav=str(reference), language="en", file_path=str(out_path))
        return time.perf_counter() - start


class F5Engine:
    """F5-TTS. Whole-sentence generation, so first audio = the whole sentence."""

    name = "f5-tts"

    def load(self) -> None:
        try:
            from f5_tts.api import F5TTS
        except ImportError as exc:
            raise EngineUnavailable("f5-tts is not installed") from exc
        self.device = _device()
        self._tts = F5TTS()

    def speak(self, text: str, reference: Path, out_path: Path) -> float:
        start = time.perf_counter()
        # An empty ref_text makes F5-TTS transcribe the reference itself.
        self._tts.infer(ref_file=str(reference), ref_text="", gen_text=text, file_wave=str(out_path))
        return time.perf_counter() - start


ENGINES = {"xtts": XTTSEngine, "f5": F5Engine}


def check_reference(path: Path) -> None:
    if not path.is_file():
        sys.exit(f"Recording not found: {path}\nGive the path to your own WAV file (1 to 3 minutes, mono, quiet room).")
    if path.suffix.lower() != ".wav":
        sys.exit(f"Expected a .wav file, got: {path.name}")


def run(engines: list[Engine], reference: Path, out_dir: Path, log=print) -> list[dict]:
    """Run every engine on every test sentence. An engine that cannot run is reported, not fatal."""
    out_dir.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = []
    for engine in engines:
        try:
            engine.load()
        except EngineUnavailable as exc:
            log(f"{engine.name}: skipped ({exc})")
            rows.append({"engine": engine.name, "skipped": str(exc)})
            continue
        for label, text in SENTENCES.items():
            out_path = out_dir / f"{engine.name}_{label}.wav"
            seconds = engine.speak(text, reference, out_path)
            log(f"{engine.name:10} {label:6} first audio {seconds * 1000:7.0f} ms  {engine.device}  -> {out_path.name}")
            rows.append(
                {
                    "engine": engine.name,
                    "sentence": label,
                    "ms": seconds * 1000,
                    "device": engine.device,
                    "file": out_path.name,
                }
            )
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recording", type=Path, help="WAV file of your voice")
    parser.add_argument("--engines", default=",".join(ENGINES), help="comma list from: " + ", ".join(ENGINES))
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="folder for samples (keep it git-ignored)")
    args = parser.parse_args(argv)
    check_reference(args.recording)
    names = [n.strip() for n in args.engines.split(",") if n.strip()]
    unknown = [n for n in names if n not in ENGINES]
    if unknown:
        sys.exit(f"Unknown engine: {', '.join(unknown)}. Choose from: {', '.join(ENGINES)}")
    run([ENGINES[n]() for n in names], args.recording, args.out)
    print(f"Samples are in {args.out} (git-ignored). Listen to them, then fill in FINDINGS.md.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
