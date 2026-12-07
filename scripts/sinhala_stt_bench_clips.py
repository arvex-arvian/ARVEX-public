"""Sinhala speech-to-text bench: the clips folder and scoring (moved from sinhala_stt_bench.py in #1772)."""

from __future__ import annotations

import contextlib
import os
import re
import sys
import unicodedata
import wave
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from arvex.accent import align, wer  # noqa: E402
from arvex.audio import SAMPLE_RATE  # noqa: E402
from arvex.voiceid import VoiceIdError  # noqa: E402

TOP_LEVEL = "clips"  # category of clips straight in the folder, not in a subfolder
_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200c\u200d"))  # ZWNJ, ZWJ: how a conjunct is drawn, not a different word


def default_folder() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    return Path(base) / "ARVEX" / "sinhala-bench"


# ---------------------------------------------------------------- clips and scoring

@dataclass
class Clip:
    path: Path
    reference: str
    category: str
    seconds: float


def _wav_format(path: Path) -> tuple[int, int, int, int]:
    """(channels, sample width, rate, frames). Raises VoiceIdError if it isn't a readable WAV."""
    try:
        with contextlib.closing(wave.open(str(path), "rb")) as w:
            return w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
    except (OSError, EOFError, wave.Error) as exc:
        raise VoiceIdError("not a readable WAV") from exc


def pair_clips(folder: Path) -> tuple[list[Clip], list[str]]:
    """Every .wav with a non-empty .txt next to it, in name order, and a warning for each file left out."""
    clips: list[Clip] = []
    warnings: list[str] = []
    for txt in sorted(folder.rglob("*.txt")):
        if not txt.with_suffix(".wav").exists():
            warnings.append(f"{txt.relative_to(folder)}: no .wav with this name, skipped")
    for wav in sorted(folder.rglob("*.wav")):
        name = wav.relative_to(folder)
        txt = wav.with_suffix(".txt")
        if not txt.exists():
            warnings.append(f"{name}: no .txt next to it, skipped")
            continue
        try:
            reference = txt.read_text(encoding="utf-8-sig").strip()
            channels, width, rate, frames = _wav_format(wav)
        except (OSError, UnicodeDecodeError, VoiceIdError):
            warnings.append(f"{name}: it or its .txt can't be read, skipped")
            continue
        if not reference:
            warnings.append(f"{name}: its .txt is empty, skipped")
            continue
        if (channels, width, rate) != (1, 2, SAMPLE_RATE) or not frames:
            warnings.append(f"{name}: not 16 kHz mono 16-bit audio, skipped (see the doc to convert it)")
            continue
        category = name.parts[0] if len(name.parts) > 1 else TOP_LEVEL
        clips.append(Clip(wav, reference, category, frames / rate))
    return clips, warnings


def normalise_si(text: str) -> str:
    """The same text on both sides before scoring: NFC, no ZWJ/ZWNJ, no punctuation, Latin lowercase, single spaces."""
    text = unicodedata.normalize("NFC", text).translate(_ZERO_WIDTH)
    text = "".join(" " if unicodedata.category(c).startswith("P") else c for c in text)
    return re.sub(r"\s+", " ", text.lower()).strip()


def score(ref: str, hyp: str) -> tuple[int, int, int, int]:
    """(word errors, reference words, character errors, reference characters); characters leave out spaces."""
    ref, hyp = normalise_si(ref), normalise_si(hyp)
    word_errors, words = wer(align(ref.split(), hyp.split()))
    char_errors, chars = wer(align(list(ref.replace(" ", "")), list(hyp.replace(" ", ""))))
    return word_errors, words, char_errors, chars
