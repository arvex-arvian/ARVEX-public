"""Sinhala speech-to-text bench: one model's rows and the results table (moved from sinhala_stt_bench.py in #1772)."""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sinhala_stt_bench_clips import Clip, score  # noqa: E402
from sinhala_stt_bench_models import Candidate  # noqa: E402

from arvex.accent import MAX_SECONDS_PER_SENTENCE, TIE_POINTS  # noqa: E402
from arvex.voiceid import load_wav  # noqa: E402

# Judged per clip, like the accent check (#259): Whisper pads every clip to a 30 s window, so a short clip isn't
# faster in proportion and RTF alone would misjudge it. RTF stays in the table for reference.
MAX_SECONDS = MAX_SECONDS_PER_SENTENCE  # 1.5 s per clip on the GPU
EN_CATEGORIES = ("mixed", "commands")  # also decoded with language="en": app names are English
MAX_ERROR = 160  # characters of an error kept in the table


# ---------------------------------------------------------------- one model

@dataclass
class Row:
    model: str
    language: str
    category: str
    clips: int = 0
    wer: float = 0.0
    cer: float = 0.0
    sec_per_clip: float = 0.0
    rtf: float = 0.0
    peak_vram_mb: int | None = None
    peak_ram_mb: int = 0
    error: str | None = None
    recommendable: bool = True


def _short(exc: BaseException) -> str:
    first = (str(exc).strip().splitlines() or [""])[0]
    return f"{type(exc).__name__}: {first}"[:MAX_ERROR] if first else type(exc).__name__


def _language_name(language: str | None) -> str:
    return "auto" if language is None else language


def _applies(language: str | None, category: str) -> bool:
    return language != "en" or category in EN_CATEGORIES


def _percent(errors: int, total: int) -> float:
    return 100.0 * errors / total if total else 0.0


def run_candidate(candidate: Candidate, clips: list[Clip], read: Callable[[Path], np.ndarray] | None = None,
                  clock: Callable[[], float] = time.perf_counter) -> list[Row]:
    """Load once, warm up on the first clip (untimed), then one row per language and category, plus "all".

    A load failure raises: the caller turns it into an error row. A decode failure only fails its language.
    """
    read = read or _read_audio
    candidate.load()
    audio = {clip.path: read(clip.path) for clip in clips}
    if clips:
        candidate.transcribe(audio[clips[0].path], candidate.languages[0])
    rows: list[Row] = []
    categories = sorted({c.category for c in clips})
    for language in candidate.languages:
        used = [c for c in clips if _applies(language, c.category)]
        if not used:
            continue
        lang = _language_name(language)
        try:
            totals = {}
            for clip in used:
                start = clock()
                heard = candidate.transcribe(audio[clip.path], language)
                seconds = clock() - start
                totals[clip.path] = (*score(clip.reference, heard), seconds)
        except Exception as exc:  # one language failing (a decode error, out of memory) must not lose the others
            rows.append(Row(candidate.name, lang, "all", error=_short(exc)))
            continue
        groups = [c for c in categories if any(clip.category == c for clip in used)]
        for category in [*groups, "all"]:  # "all" always, even for one category: recommend() reads it
            group = [c for c in used if category in ("all", c.category)]
            rows.append(_row(candidate.name, lang, category, group, totals))
    return rows


def _row(model: str, language: str, category: str, group: list[Clip], totals: dict) -> Row:
    we = sum(totals[c.path][0] for c in group)
    words = sum(totals[c.path][1] for c in group)
    ce = sum(totals[c.path][2] for c in group)
    chars = sum(totals[c.path][3] for c in group)
    decode = sum(totals[c.path][4] for c in group)
    audio = sum(c.seconds for c in group)
    return Row(model, language, category, len(group), _percent(we, words), _percent(ce, chars),
               decode / len(group), decode / audio if audio else 0.0)


def _read_audio(path: Path) -> np.ndarray:
    return load_wav(path)[0]


# ---------------------------------------------------------------- results

def _measured(rows: list[Row]) -> list[Row]:
    """The "all" rows of allowed models that ran. Only si and auto count: "en" is decoded on the mixed folders
    only, so its "all" isn't comparable."""
    return [r for r in rows if r.category == "all" and r.error is None and r.recommendable and r.clips
            and r.language != "en"]


def recommend(rows: list[Row], max_seconds: float = MAX_SECONDS) -> Row | None:
    """Lowest WER over all clips among allowed models that meet the speed bar; within TIE_POINTS the faster wins."""
    fast = [r for r in _measured(rows) if r.sec_per_clip <= max_seconds]
    if not fast:
        return None
    best = min(r.wer for r in fast)
    return min((r for r in fast if r.wer <= best + TIE_POINTS), key=lambda r: (r.sec_per_clip, r.wer))


def render(rows: list[Row]) -> str:
    lines = ["| model | language | category | clips | WER % | CER % | s/clip | RTF | peak VRAM MB | peak RAM MB "
             "| note |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        vram = "n/a" if r.peak_vram_mb is None else str(r.peak_vram_mb)
        if r.error:
            lines.append(f"| {r.model} | {r.language} | {r.category} | - | - | - | - | - | {vram} | {r.peak_ram_mb} "
                         f"| error: {r.error.replace('|', '/')} |")
            continue
        note = "" if r.recommendable else "licence: not recommendable"
        lines.append(f"| {r.model} | {r.language} | {r.category} | {r.clips} | {r.wer:.1f} | {r.cer:.1f} "
                     f"| {r.sec_per_clip:.2f} | {r.rtf:.2f} | {vram} | {r.peak_ram_mb} | {note} |")
    return "\n".join(lines)


@dataclass
class Bench:
    rows: list[Row] = field(default_factory=list)
    recommended: Row | None = None
